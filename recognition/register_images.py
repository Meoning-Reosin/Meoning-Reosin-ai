### 참조 사진 등록: Blob curated 컨테이너 → DB place_images ###
# 참조 사진을 Blob에 올린 뒤, build_index.py를 돌리기 전에 실행

'''
하는 일
  Blob curated 컨테이너의 {place_id}/{파일 이름} 사진을 훑어서
  DB place_images에 참조 사진(is_reference = true)으로 등록
  → build_index.py는 place_images의 참조 사진만 벡터로 만들기 때문에, 등록이 먼저 되어 있어야 함

Blob 구조
  curated 컨테이너 / {place_id}/{파일 이름}   (place_images.blob_path = 컨테이너 기준 경로, curated/는 붙이지 않음)

등록 규칙
  - 첫 폴더 이름이 places에 있는 place_id인 사진만 등록 (숫자가 아니거나 places에 없는 폴더는 건너뜀)
  - 확장자가 REGISTER_IMAGE_EXTENSIONS에 있는 파일만 등록
  - 이미 등록된 blob_path는 건드리지 않음 → 여러 번 실행해도 안전
      표시용 사진(is_reference = false)으로 등록된 경로나 다른 place_id로 등록된 경로는 바꾸지 않고 경고만 출력
  - 한 묶음으로 저장: 중간에 실패하면 DB는 예전 그대로
  - image_id, created_at, sort_order는 DB 기본값. 출처·라이선스는 선택 (--source, --license, --license-url)

접속
  - DB: .env의 DATABASE_URL (places 읽기, place_images 읽기·쓰기 권한 필요)
  - Blob: Azure 로그인(Entra ID) 계정으로 접속 (연결 문자열·키 없음)
          로컬에서는 먼저 `az login`, 계정에 Storage Blob Data Reader 역할 필요 (목록 읽기만 함)

설정 (.env로 바꿀 수 있음)
  - AZURE_STORAGE_ACCOUNT_URL, AZURE_STORAGE_CONTAINER (build_index.py와 같음)
  - REGISTER_IMAGE_EXTENSIONS: 등록할 사진 확장자, 쉼표로 구분 (안 적으면 DEFAULT_IMAGE_EXTENSIONS)

실행
  python recognition/register_images.py --dry-run    # 등록할 사진 목록만 출력 (DB 저장 없음)
  python recognition/register_images.py              # 실제 실행
  python recognition/register_images.py --source "AI Hub" --license "라이선스 이름"   # 출처·라이선스를 같이 기록 (이번에 새로 등록하는 줄에만)
'''

import argparse
import os
import posixpath
import sys

import psycopg
from azure.identity import DefaultAzureCredential
from azure.storage.blob import BlobServiceClient
from dotenv import load_dotenv


## 설정
DEFAULT_CONTAINER = "curated"                          # 참조 사진이 들어 있는 Blob 컨테이너
DEFAULT_IMAGE_EXTENSIONS = ".jpg,.jpeg,.png,.webp"     # REGISTER_IMAGE_EXTENSIONS를 안 적었을 때 등록할 확장자
MAX_PLACE_ID = 2147483647                              # places.place_id가 integer라 이보다 큰 폴더 이름은 번호로 안 봄


# 1. DB에서 읽기
SELECT_PLACE_IDS = "SELECT place_id FROM places"

# 이번에 Blob에서 찾은 경로 중 이미 place_images에 있는 것
SELECT_REGISTERED = "SELECT blob_path, place_id, is_reference FROM place_images WHERE blob_path = ANY(%s)"


def load_place_ids(conn):
    '''→ {place_id, ...}'''
    with conn.cursor() as cur:
        cur.execute(SELECT_PLACE_IDS)
        return {row[0] for row in cur.fetchall()}


def load_registered(conn, blob_paths):
    '''→ {blob_path: (place_id, is_reference)}'''
    with conn.cursor() as cur:
        cur.execute(SELECT_REGISTERED, (list(blob_paths),))
        return {path: (place_id, is_ref) for path, place_id, is_ref in cur.fetchall()}


# 2. Blob 경로 → 등록할 줄 고르기
def list_blob_paths(container):
    '''컨테이너의 모든 파일 경로 (Blob 읽는 방식이 바뀌면 이 함수만 교체)'''
    return [blob.name for blob in container.list_blobs()]


def parse_blob_path(blob_path, extensions):
    '''
    → (place_id, None)  등록 후보
    → (None, 이유)      건너뜀
    {place_id}/{파일 이름} 모양이어야 하고(더 깊은 폴더는 허용), 확장자가 extensions 안에 있어야 함
    '''
    parts = blob_path.split("/")
    if len(parts) < 2 or not parts[-1]:
        return None, "{place_id}/{파일 이름} 모양이 아님"
    folder = parts[0]
    if not (folder.isascii() and folder.isdigit()):
        return None, f"첫 폴더 '{folder}'가 place_id(숫자)가 아님"
    if int(folder) > MAX_PLACE_ID:
        return None, f"첫 폴더 '{folder}'가 place_id로 쓰기엔 너무 큰 숫자"
    extension = posixpath.splitext(parts[-1])[1].lower()
    if extension not in extensions:
        return None, f"사진 확장자가 아님 ('{extension}')"
    return int(folder), None


def plan_registration(blob_paths, place_ids, registered, extensions):
    '''
    Blob 경로 목록 → 무엇을 등록하고 무엇을 건너뛸지
    → {"insert": [(place_id, blob_path)],  새로 등록할 줄
       "already": 이미 참조 사진으로 등록되어 있는 개수,
       "skipped": [(blob_path, 이유)],      건너뜀 (사진이 아니거나 폴더 이름이 이상한 것)
       "warnings": [(blob_path, 이유)]}     이미 다르게 등록되어 있어서 바꾸지 않은 것
    '''
    plan = {"insert": [], "already": 0, "skipped": [], "warnings": []}
    for blob_path in sorted(blob_paths):
        place_id, reason = parse_blob_path(blob_path, extensions)
        if reason:
            plan["skipped"].append((blob_path, reason))
        elif place_id not in place_ids:
            plan["skipped"].append((blob_path, f"places에 없는 place_id={place_id}"))
        elif blob_path in registered:
            registered_place_id, is_reference = registered[blob_path]
            if not is_reference:
                plan["warnings"].append((blob_path, "이미 표시용 사진(is_reference=false)으로 등록되어 있어 바꾸지 않음"))
            elif registered_place_id != place_id:
                plan["warnings"].append((blob_path, f"이미 다른 place_id={registered_place_id}로 등록되어 있어 바꾸지 않음"))
            else:
                plan["already"] += 1
        else:
            plan["insert"].append((place_id, blob_path))
    return plan


# 3. DB 저장
# image_id, created_at, sort_order는 DB 기본값. 같은 blob_path가 먼저 들어가 있으면 건너뜀
INSERT_IMAGE = """
    INSERT INTO place_images (place_id, blob_path, is_reference, source, license, license_url)
    VALUES (%s, %s, true, %s, %s, %s)
    ON CONFLICT (blob_path) DO NOTHING
"""


def register_images(conn, rows, source, license_name, license_url):
    '''
    rows: [(place_id, blob_path), ...] → 실제로 새로 들어간 줄 수
    한 묶음: 전부 성공하면 commit, 중간에 실패하면 rollback (DB는 예전 그대로)
    '''
    inserted = 0
    try:
        with conn.cursor() as cur:
            for place_id, blob_path in rows:
                cur.execute(INSERT_IMAGE, (place_id, blob_path, source, license_name, license_url))
                inserted += cur.rowcount
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return inserted


# DB 접속
def connect_db():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL이 .env에 없음")
    return psycopg.connect(database_url)


# Blob 컨테이너 접속 (build_index.py와 같음. 접속 방식이 바뀌면 이 함수만 교체)
def connect_container():
    '''
    DefaultAzureCredential: 로컬에서는 az login 계정, Azure 안에서는 관리 ID를 자동으로 사용
    '''
    account_url = os.getenv("AZURE_STORAGE_ACCOUNT_URL")
    container_name = os.getenv("AZURE_STORAGE_CONTAINER", DEFAULT_CONTAINER)
    if not account_url:
        sys.exit("AZURE_STORAGE_ACCOUNT_URL이 .env에 없음 (예: https://<스토리지 계정>.blob.core.windows.net)")
    service = BlobServiceClient(account_url=account_url, credential=DefaultAzureCredential())
    return service.get_container_client(container_name)


# .env의 사진 확장자 읽기: ".jpg, PNG" → {".jpg", ".png"}
def read_extensions():
    value = os.getenv("REGISTER_IMAGE_EXTENSIONS", DEFAULT_IMAGE_EXTENSIONS)
    extensions = set()
    for item in value.split(","):
        item = item.strip().lower()
        if item:
            extensions.add(item if item.startswith(".") else "." + item)
    if not extensions:
        sys.exit(f"REGISTER_IMAGE_EXTENSIONS가 비어 있음: {value!r}")
    return extensions


def parse_args():
    parser = argparse.ArgumentParser(description="Blob curated 컨테이너의 {place_id}/ 사진 → DB place_images (참조 사진으로 등록)")
    parser.add_argument("--dry-run", action="store_true", help="등록할 사진 목록만 출력 (DB 저장 없음)")
    parser.add_argument("--source", help="출처 (예: AI Hub). 새로 등록하는 줄에만 기록")
    parser.add_argument("--license", dest="license_name", help="라이선스 이름. 새로 등록하는 줄에만 기록")
    parser.add_argument("--license-url", help="라이선스 주소. 새로 등록하는 줄에만 기록")
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()
    extensions = read_extensions()

    #1. Blob 목록 + DB 읽기
    conn = connect_db()
    place_ids = load_place_ids(conn)
    if not place_ids:
        conn.close()
        sys.exit("places가 비어 있음 → 장소를 먼저 넣어야 함")

    blob_paths = list_blob_paths(connect_container())
    if not blob_paths:
        conn.close()
        sys.exit("Blob 컨테이너가 비어 있음 → 사진을 먼저 올려야 함")
    registered = load_registered(conn, blob_paths)

    #2. 등록할 줄 고르기
    plan = plan_registration(blob_paths, place_ids, registered, extensions)
    for blob_path, reason in plan["skipped"]:
        print(f"[건너뜀] {blob_path}: {reason}")
    for blob_path, reason in plan["warnings"]:
        print(f"[경고] {blob_path}: {reason}")
    print(
        f"Blob 파일 {len(blob_paths)}개 → 새로 등록 {len(plan['insert'])}장, 이미 등록 {plan['already']}장, "
        f"건너뜀 {len(plan['skipped'])}개, 경고 {len(plan['warnings'])}개 (확장자 {', '.join(sorted(extensions))})"
    )

    #--dry-run이면 목록만 출력
    if args.dry_run:
        for place_id, blob_path in plan["insert"]:
            print(f"  place_id={place_id} {blob_path}")
        conn.close()
        return

    if not plan["insert"]:
        conn.close()
        print("새로 등록할 사진이 없음 → DB는 바꾸지 않음")
        return

    #3. DB 저장 (한 묶음)
    inserted = register_images(conn, plan["insert"], args.source, args.license_name, args.license_url)
    conn.close()
    print(f"끝: place_images에 {inserted}장 등록 (is_reference = true). 다음: python recognition/build_index.py --dry-run")


## 실행
if __name__ == "__main__":
    main()
