### 검수된 추천 태그 임베딩 → DB 저장 ###
# tags.csv 검수 후, 또는 임베딩 모델을 바꿀 때 실행
# DB의 place_axis_tags를 채우는 2단계 

'''
흐름
  1. recommend/tags.csv에서 reviewed: true이고 태그가 있는 줄만 읽음
     영어 태그(tags_en)는 reviewed_en: true인 줄만 함께 읽음 (검수 전 영어는 DB에 넣지 않음)
  2. 줄마다 "축 이름: 태그. 근거" 글을 만들어 Azure OpenAI 임베딩 → 길이 1로 정규화
  3. 축 점수 = 줄 벡터 ↔ 축 설명(axes.description_ko) 벡터의 코사인 유사도
     점수·임베딩은 한국어 태그 기준이고, 영어 태그는 영어 화면의 칩 이름으로만 쓰임
  4. DB place_axis_tags에서 같은 모델 버전의 줄을 모두 지우고 새로 넣음 (한 묶음으로 실행)
     → tags.csv에서 고치거나 비운 줄이 DB에도 그대로 반영됨

접속
  - DB: .env의 DATABASE_URL (axes 읽기, place_axis_tags 쓰기 권한)
  - Azure OpenAI: .env의 AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_KEY, AZURE_OPENAI_EMBED_DEPLOYMENT

  임베딩을 모두 끝낸 뒤에 DB를 바꿈 → 중간에 실패하면 DB는 예전 그대로

실행
  python recommend/embed_tags.py            # 실제 실행
  python recommend/embed_tags.py --dry-run  # 넣을 줄 목록만 출력 (임베딩 호출·DB 저장 없음)
'''

import argparse
import csv
import math
import os
import sys
import time
from pathlib import Path

import httpx
import psycopg
from dotenv import load_dotenv


## 설정
API_VERSION = "2024-10-21"                       # Azure OpenAI REST API 형식 버전 (모델 버전 아님)
EMBED_BATCH = 100                                # 임베딩 한 번에 묶어 보낼 글 개수
MAX_RETRY = 5                                    # 429 -> 다시 시도할 횟수
RETRY_WAIT = 10                                  # 429 -> retry까지 쉬는 시간
EMBEDDING_DIM = 1536                             # text-embedding-3-small 벡터 길이 → vector(1536)
TAGS_FILE = Path(__file__).parent / "tags.csv"   # extract_tags.py가 만든 파일


# 1. tags.csv 읽기
def split_tags(text):
    '''"개화기, 1885년" → ["개화기", "1885년"]'''
    return [tag.strip() for tag in text.split(",") if tag.strip()]


def load_reviewed_rows():
    '''
    → [{"place_id", "axis", "tags", "tags_en", "evidence"}, ...]
    reviewed가 true이고 태그가 있는 줄만 (검수 전 줄, 태그가 빈 줄은 빠짐)
    tags_en은 reviewed_en이 true인 줄만 읽고, 아니면 [] (DB에는 빈 영어 태그로 들어가 한국어로 보임)
    영어 태그가 있는데 한국어와 개수가 다르면 멈춤 (칩 이름이 엇갈리지 않게)
    같은 장소·축 줄이 두 번 있으면 멈춤 (어느 쪽이 맞는지 사람이 정해야 함)
    '''
    if not TAGS_FILE.exists():
        sys.exit(f"{TAGS_FILE}이 없음 (extract_tags.py를 먼저 실행)")

    rows = []
    seen = set()   # 이미 읽은 (place_id, axis)
    with open(TAGS_FILE, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            # 엑셀로 저장하면 TRUE처럼 대문자가 될 수 있음 → 소문자로 비교
            if row["reviewed"].strip().lower() != "true":
                continue
            tags = split_tags(row["tags"])
            if not tags:
                continue

            place_id, axis = int(row["place_id"]), row["axis"].strip()
            if (place_id, axis) in seen:
                sys.exit(f"tags.csv에 같은 줄이 두 번 있음: place_id={place_id} axis={axis}")
            seen.add((place_id, axis))

            # 영어 태그: 검수가 끝난 줄(reviewed_en: true)만. 칸이 없는 예전 파일이면 빈 값
            tags_en = split_tags(row.get("tags_en") or "") if (row.get("reviewed_en") or "").strip().lower() == "true" else []
            if tags_en and len(tags_en) != len(tags):
                sys.exit(f"tags_en 개수가 tags와 다름: place_id={place_id} axis={axis} (한국어 {len(tags)}개, 영어 {len(tags_en)}개)")

            rows.append({"place_id": place_id, "axis": axis, "tags": tags, "tags_en": tags_en, "evidence": row["evidence"].strip()})
    return rows


# 2. DB에서 축 읽기
SELECT_AXES = """
    SELECT axis_id, key, name_ko, description_ko
    FROM axes
    ORDER BY axis_id
"""


def load_axes(conn):
    '''
    → {key: {"axis_id", "name_ko", "description_ko"}}
    예: {"religion": {"axis_id": 3, "name_ko": "종교", "description_ko": "선교·신앙 …"}}
    tags.csv의 axis 칸(key)으로 바로 찾을 수 있게 key를 기준으로 묶음
    '''
    with conn.cursor() as cur:
        cur.execute(SELECT_AXES)
        return {
            key: {"axis_id": axis_id, "name_ko": name_ko, "description_ko": description_ko}
            for axis_id, key, name_ko, description_ko in cur.fetchall()
        }


def check_axes(rows, axes):
    '''
    tags.csv에 axes 표에 없는 축이 있으면 멈춤 (오타이거나 axes에 아직 안 넣은 축)
    축 설명(description_ko)이 비어 있어도 멈춤 (축 점수의 기준이 없음)
    '''
    unknown = sorted({row["axis"] for row in rows} - set(axes))
    if unknown:
        sys.exit(f"axes 표에 없는 축: {unknown}")
    no_description = sorted(key for key, axis in axes.items() if not (axis["description_ko"] or "").strip())
    if no_description:
        sys.exit(f"axes.description_ko가 비어 있는 축: {no_description}")


# 3. 임베딩할 글 만들기
def build_text(row, axes):
    '''
    "축 이름: 태그. 근거"
    예: "종교: 감리교 선교. 배재학당은 1885년 미국 감리교 선교사 …"
    근거가 비어 있으면 "종교: 감리교 선교"까지만
    '''

    #축 이름 + 태그 + 근거 형태로 
    text = f'{axes[row["axis"]]["name_ko"]}: {", ".join(row["tags"])}'
    if row["evidence"]:
        text += f'. {row["evidence"]}'
    return text


# 4. 임베딩 호출
# 벡터를 길이 1로 정규화 (build_index.py와 같음)
def normalize(vector):
    length = math.sqrt(sum(x * x for x in vector))
    if length == 0:
        raise ValueError()
    return [x / length for x in vector]


def embed_batch(client, deployment, texts):
    '''
    글 여러 개 → 벡터 여러 개 (texts와 같은 순서), 실패하면 None
    '''
    url = f"/openai/deployments/{deployment}/embeddings"
    params = {"api-version": API_VERSION}

    for _ in range(MAX_RETRY):
        try:
            response = client.post(url, params=params, json={"input": texts})
        except httpx.RequestError as e:   # 연결 끊김, 시간 초과
            print(f"   연결 실패 ({type(e).__name__}), {RETRY_WAIT}초 뒤 다시")
            time.sleep(RETRY_WAIT)
            continue

        #너무 많은 요청(429)면 쉬고 다시
        if response.status_code == 429:
            time.sleep(RETRY_WAIT)
            continue
        if response.status_code == 200:
            # 응답의 index 순서대로 정렬 → 보낸 글 순서와 맞춤
            data = sorted(response.json()["data"], key=lambda d: d["index"])
            return [d["embedding"] for d in data]
        #그 외 실패
        print(f"   실패 ({response.status_code}): {response.text[:150]}")
        return None

    return None


def embed_all(client, deployment, texts):
    '''
    EMBED_BATCH개씩 나눠 보냄 → 정규화한 벡터 목록 (texts와 같은 순서)
    하나라도 실패하면 멈춤 → DB는 아직 손대지 않은 상태
    '''
    vectors = []
    for start in range(0, len(texts), EMBED_BATCH):
        batch = texts[start:start + EMBED_BATCH]
        result = embed_batch(client, deployment, batch)
        if result is None or len(result) != len(batch):
            sys.exit("임베딩 실패 → DB는 바꾸지 않고 멈춤")

        for vector in result:
            if len(vector) != EMBEDDING_DIM:
                sys.exit(f"벡터 길이가 {len(vector)}개 ({EMBEDDING_DIM}개여야 함, 모델 확인)")
            vectors.append(normalize(vector))
        print(f"  임베딩 {len(vectors)}/{len(texts)}")
    return vectors


# 5. 축 점수 계산
def dot(a, b):
    '''내적 (둘 다 길이 1이면 코사인 유사도)'''
    return sum(x * y for x, y in zip(a, b))


def axis_scores(rows, row_vectors, axis_vectors):
    '''
    줄마다 축 점수 = 줄 벡터 ↔ 그 축 설명 벡터의 코사인 유사도 (0~1로 자름)
    axis_vectors: {key: 축 설명 벡터}
    → [점수, ...] (rows와 같은 순서)
    '''
    scores = []
    for row, vector in zip(rows, row_vectors):
        score = dot(vector, axis_vectors[row["axis"]])
        scores.append(min(1.0, max(0.0, score)))
    return scores


# 6. DB 저장 (지우기 + 넣기를 한 묶음으로)
DELETE_TAGS = "DELETE FROM place_axis_tags WHERE model_version = %s"

INSERT_TAG = """
    INSERT INTO place_axis_tags (place_id, axis_id, model_version, tags, tags_en, evidence, reviewed, score, embedding)
    VALUES (%s, %s, %s, %s, %s, %s, true, %s, %s::vector)
"""


# pgvector 입력 형식으로 바꾸기: [0.1, 0.2] → "[0.1,0.2]" (build_index.py와 같음)
def to_pgvector(vector):
    return "[" + ",".join(str(x) for x in vector) + "]"


def replace_tags(conn, model_version, records):
    '''
    같은 모델 버전의 줄을 모두 지우고 records로 새로 넣음
    → tags.csv에서 고치거나 비운 줄이 DB에도 그대로 반영됨
    한 묶음: 전부 성공하면 commit, 중간에 실패하면 rollback (DB는 예전 그대로)
    records: [{"place_id", "axis_id", "tags", "tags_en", "evidence", "score", "embedding"}, ...]
    tags, tags_en은 파이썬 리스트 → DB text[] 로 들어감
    '''
    params = [
        (r["place_id"], r["axis_id"], model_version, r["tags"], r["tags_en"], r["evidence"], r["score"], to_pgvector(r["embedding"]))
        for r in records
    ]
    try:
        with conn.cursor() as cur:
            cur.execute(DELETE_TAGS, (model_version,))
            cur.executemany(INSERT_TAG, params)
        conn.commit()
    except Exception:
        conn.rollback()
        raise


# Azure OpenAI 클라이언트
def make_openai_client():
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    key = os.getenv("AZURE_OPENAI_KEY")
    if not endpoint or not key:
        sys.exit("AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_KEY가 .env에 없음")

    headers = {"api-key": key, "Content-Type": "application/json"}
    return httpx.Client(base_url=endpoint.rstrip("/"), headers=headers, timeout=60)


# DB 접속
def connect_db():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL이 .env에 없음")
    return psycopg.connect(database_url)


def parse_args():
    parser = argparse.ArgumentParser(description="tags.csv 검수된 줄 → Azure OpenAI 임베딩 → 축 점수 → place_axis_tags")
    parser.add_argument("--dry-run", action="store_true", help="넣을 줄 목록만 출력 (임베딩 호출·DB 저장 없음)")
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()
    model_version = os.getenv("EMBED_MODEL_VERSION", "text-embedding-3-small")

    #1. tags.csv에서 검수된 줄 읽기
    rows = load_reviewed_rows()
    english = sum(1 for row in rows if row["tags_en"])
    print(f"검수된 줄: {len(rows)}개, 그중 영어 태그가 있는 줄 {english}개 (모델 버전 {model_version})")
    if not rows:
        sys.exit("넣을 줄이 없음 → DB는 바꾸지 않음")

    #2. DB에서 축 읽기 + tags.csv의 축 확인
    conn = connect_db()
    axes = load_axes(conn)
    check_axes(rows, axes)

    #3. 임베딩할 글 만들기
    texts = [build_text(row, axes) for row in rows]

    #--dry-run이면 목록만 출력
    if args.dry_run:
        for row, text in zip(rows, texts):
            print(f"  place_id={row['place_id']} {row['axis']}: {text[:60]}")
        conn.close()
        return

    deployment = os.getenv("AZURE_OPENAI_EMBED_DEPLOYMENT")
    if not deployment:
        sys.exit("AZURE_OPENAI_EMBED_DEPLOYMENT가 .env에 없음 (예: emb-small)")

    #4. 임베딩: 줄 글 + 축 설명을 한꺼번에 (실패하면 여기서 멈춤, DB는 그대로)
    axis_keys = list(axes)
    descriptions = [axes[key]["description_ko"] for key in axis_keys]
    client = make_openai_client()
    vectors = embed_all(client, deployment, texts + descriptions)
    client.close()
    row_vectors = vectors[:len(texts)]                          # 앞쪽 = 줄 벡터
    axis_vectors = dict(zip(axis_keys, vectors[len(texts):]))   # 뒤쪽 = 축 설명 벡터

    #5. 축 점수
    scores = axis_scores(rows, row_vectors, axis_vectors)

    #6. DB 저장 (같은 모델 버전 줄을 지우고 새로 넣기)
    records = [
        {
            "place_id": row["place_id"],
            "axis_id": axes[row["axis"]]["axis_id"],
            "tags": row["tags"],
            "tags_en": row["tags_en"],
            "evidence": row["evidence"],
            "score": score,
            "embedding": vector,
        }
        for row, vector, score in zip(rows, row_vectors, scores)
    ]
    replace_tags(conn, model_version, records)
    conn.close()
    print(f"끝: place_axis_tags에 {len(records)}줄 저장 (모델 버전 {model_version})")


## 실행
if __name__ == "__main__":
    main()
