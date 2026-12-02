### 설명(RAG)용 근거 문단 만들기 → DB 저장 ###
# 장소 해설이 추가·수정되거나 임베딩 모델을 바꿀 때 실행
# DB의 place_paragraph를 채우는 스크립트 (설명을 만들 때 근거 문단 검색에 씀)

'''
흐름
  1. DB place_scripts에서 장소 해설(한국어)을 읽음
  2. 해설을 문장으로 나누고, 글자 수 상한 안에서 이웃 문장을 합쳐 문단으로 만듦
  3. 문단마다 Azure OpenAI 임베딩 → 길이 1로 정규화
  4. DB place_paragraph에서 같은 원본(source)·모델 버전의 줄을 모두 지우고 새로 넣음
     → 해설이 바뀌거나 줄어든 것이 DB에도 그대로 반영됨

원본을 바꾸려면 (예: 나중에 장소 소개)
  - 1번의 SQL(SELECT_SCRIPTS)과 SOURCE 값만 바꿈. 2번 이후는 그대로
  - place_scripts는 언어마다 한 줄(language, content)이라 SCRIPT_LANGUAGE(ko) 줄만 읽음

접속
  - DB: .env의 DATABASE_URL (place_scripts, places 읽기 / place_paragraph 쓰기 권한)
  - Azure OpenAI: .env의 AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_KEY, AZURE_OPENAI_EMBED_DEPLOYMENT

설정 (.env로 바꿀 수 있음)
  - RAG_PARAGRAPH_MAX_CHARS: 한 문단의 글자 수 상한 (안 적으면 DEFAULT_PARAGRAPH_MAX_CHARS)
  - EMBED_MODEL_VERSION: DB model_version에 들어갈 모델 이름 (백엔드의 같은 이름 설정과 같아야 비교할 수 있음)

  임베딩을 모두 끝낸 뒤에 DB를 바꿈 → 중간에 실패하면 DB는 예전 그대로
  paragraph_id는 DB가 붙이는 번호라 실행할 때마다 바뀜 (설명 요청 안에서만 쓰는 번호라 괜찮음)

실행
  python description/load_paragraphs.py            # 실제 실행
  python description/load_paragraphs.py --dry-run  # 장소별 문단 수만 출력 (임베딩 호출·DB 저장 없음)
'''

import argparse
import math
import os
import re
import sys
import time

import httpx
import psycopg
from dotenv import load_dotenv


## 설정
SOURCE = "script"                    # place_paragraph.source 값 (해설 = script, 나중에 장소 소개 = intro)
SCRIPT_LANGUAGE = "ko"               # place_scripts.language 중 문단으로 만들 언어 (근거 문단은 한국어, content_ko와 같게)
DEFAULT_PARAGRAPH_MAX_CHARS = 200    # RAG_PARAGRAPH_MAX_CHARS를 안 적었을 때 쓰는 값
API_VERSION = "2024-10-21"           # Azure OpenAI REST API 형식 버전 (모델 버전 아님)
EMBED_BATCH = 100                    # 임베딩 한 번에 묶어 보낼 글 개수
MAX_RETRY = 5                        # 429 -> 다시 시도할 횟수
RETRY_WAIT = 10                      # 429 -> retry까지 쉬는 시간
EMBEDDING_DIM = 1536                 # text-embedding-3-small 벡터 길이 → vector(1536)


# 1. DB에서 해설 읽기
# 원본을 바꿀 때 고치는 곳 (장소 소개로 바꾸면 이 SQL과 SOURCE만)
# place_scripts는 (place_id, language)마다 한 줄이고 해설 글은 content 컬럼. content_ko라는 컬럼은 없다
SELECT_SCRIPTS = """
    SELECT s.place_id, p.name_ko, s.content AS content_ko
    FROM place_scripts AS s
    JOIN places AS p ON p.place_id = s.place_id
    WHERE s.language = %s
    ORDER BY s.place_id
"""


def load_scripts(conn):
    '''
    → [(place_id, name_ko, content_ko), ...]
    '''
    with conn.cursor() as cur:
        cur.execute(SELECT_SCRIPTS, (SCRIPT_LANGUAGE,))
        return cur.fetchall()


# 2. 해설 → 문단
# 문장이 끝나는 자리: 마침표·물음표·느낌표 뒤의 공백, 또는 줄바꿈
#   마침표 바로 뒤에 따옴표·괄호가 오면 ("…했다.") 그 뒤의 공백에서 나눔
#   숫자 사이의 점(3.5)처럼 공백이 없는 점은 나누지 않음
SENTENCE_BREAK = re.compile(
    r"""(?<=[.!?。])\s+"""            # 마침표 뒤 공백
    r"""|(?<=[.!?。]["'”’)」』])\s+"""  # 마침표 + 닫는 따옴표·괄호 뒤 공백
    r"""|\n+"""                      # 줄바꿈
)


def split_sentences(text):
    '''
    해설 하나 → 문장 목록 (앞뒤 공백 제거, 빈 문장은 뺌)
    예: "배재학당은 1885년에 세워졌다. 붉은 벽돌 건물이다." → ["배재학당은 1885년에 세워졌다.", "붉은 벽돌 건물이다."]
    '''
    return [s.strip() for s in SENTENCE_BREAK.split(text or "") if s.strip()]


def merge_sentences(sentences, max_chars):
    '''
    문장 목록 → 문단 목록
    앞 문장부터 차례로 모으다가, 다음 문장을 더하면 max_chars를 넘을 때 문단을 끊음
    한 문장이 혼자 max_chars보다 길어도 문장 중간에서 자르지 않고 그 문장 하나를 한 문단으로 둠
      (자르면 근거 문장이 끊겨서 나중에 근거 확인이 어려워짐)
    '''
    paragraphs = []
    current = ""   # 지금 모으는 중인 문단
    for sentence in sentences:
        if current and len(current) + 1 + len(sentence) > max_chars:   # +1 = 문장 사이 띄어쓰기
            paragraphs.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}" if current else sentence
    if current:
        paragraphs.append(current)
    return paragraphs


def make_paragraphs(text, max_chars):
    '''해설 하나 → 문단 목록 (순서 그대로, 해설이 비어 있으면 빈 목록)'''
    return merge_sentences(split_sentences(text), max_chars)


def build_records(scripts, max_chars):
    '''
    모든 장소의 해설 → 저장할 문단 목록
    → [{"place_id", "place_name", "seq", "content"}, ...]  (seq = 그 장소 안의 순서, 1부터)
    해설이 비어 있는 장소는 건너뜀 (메시지만 출력)
    같은 장소의 해설이 두 줄 이상이면 멈춤 (place_scripts는 장소당 한 줄이어야 문단 순서가 겹치지 않음)
    '''
    records = []
    seen = set()   # 이미 읽은 place_id
    for place_id, place_name, content in scripts:
        if place_id in seen:
            sys.exit(f"place_scripts에 같은 장소의 해설이 두 줄 이상 있음: place_id={place_id} {place_name}")
        seen.add(place_id)

        paragraphs = make_paragraphs(content, max_chars)
        if not paragraphs:
            print(f"[건너뜀] 해설이 비어 있음: place_id={place_id} {place_name}")
            continue
        for seq, paragraph in enumerate(paragraphs, start=1):
            records.append({"place_id": place_id, "place_name": place_name, "seq": seq, "content": paragraph})
    return records


# 3. 임베딩 호출
# 벡터를 길이 1로 정규화 (embed_tags.py와 같음)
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


# 4. DB 저장 (지우기 + 넣기를 한 묶음으로)
# paragraph_id, created_at은 DB가 알아서 채움
DELETE_PARAGRAPHS = "DELETE FROM place_paragraph WHERE source = %s AND model_version = %s"

INSERT_PARAGRAPH = """
    INSERT INTO place_paragraph (place_id, source, seq, content_ko, model_version, embedding)
    VALUES (%s, %s, %s, %s, %s, %s::vector)
"""


# pgvector 입력 형식으로 바꾸기: [0.1, 0.2] → "[0.1,0.2]" (embed_tags.py와 같음)
def to_pgvector(vector):
    return "[" + ",".join(str(x) for x in vector) + "]"


def replace_paragraphs(conn, source, model_version, records):
    '''
    같은 원본(source)·모델 버전의 줄을 모두 지우고 records로 새로 넣음
    → 해설이 바뀌거나 줄어든 것이 DB에도 그대로 반영됨
    한 묶음: 전부 성공하면 commit, 중간에 실패하면 rollback (DB는 예전 그대로)
    records: [{"place_id", "seq", "content", "embedding"}, ...]
    '''
    params = [
        (r["place_id"], source, r["seq"], r["content"], model_version, to_pgvector(r["embedding"]))
        for r in records
    ]
    try:
        with conn.cursor() as cur:
            cur.execute(DELETE_PARAGRAPHS, (source, model_version))
            cur.executemany(INSERT_PARAGRAPH, params)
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


# .env의 문단 글자 수 상한 읽기
def read_max_chars():
    value = os.getenv("RAG_PARAGRAPH_MAX_CHARS", str(DEFAULT_PARAGRAPH_MAX_CHARS))
    try:
        max_chars = int(value)
    except ValueError:
        sys.exit(f"RAG_PARAGRAPH_MAX_CHARS가 숫자가 아님: {value!r}")
    if max_chars < 1:
        sys.exit(f"RAG_PARAGRAPH_MAX_CHARS는 1 이상이어야 함: {max_chars}")
    return max_chars


def parse_args():
    parser = argparse.ArgumentParser(description="place_scripts 해설 → 문단 → Azure OpenAI 임베딩 → place_paragraph")
    parser.add_argument("--dry-run", action="store_true", help="장소별 문단 수만 출력 (임베딩 호출·DB 저장 없음)")
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()
    model_version = os.getenv("EMBED_MODEL_VERSION", "text-embedding-3-small")
    max_chars = read_max_chars()

    #1. DB에서 해설 읽기 (다 읽으면 바로 닫음)
    conn = connect_db()
    scripts = load_scripts(conn)
    if not scripts:
        conn.close()
        sys.exit("place_scripts가 비어 있음 → DB는 바꾸지 않음")

    #2. 해설 → 문단
    records = build_records(scripts, max_chars)
    places = len({r["place_id"] for r in records})
    print(f"해설 {len(scripts)}곳 → 문단 {len(records)}개 (장소 {places}곳, 상한 {max_chars}자, 모델 버전 {model_version})")
    if not records:
        conn.close()
        sys.exit("넣을 문단이 없음 → DB는 바꾸지 않음")

    #--dry-run이면 장소별 문단 수만 출력
    if args.dry_run:
        counts = {}
        for r in records:
            counts.setdefault((r["place_id"], r["place_name"]), []).append(r)
        for (place_id, place_name), items in counts.items():
            print(f"  place_id={place_id} {place_name}: 문단 {len(items)}개, 첫 문단 {items[0]['content'][:40]!r}")
        conn.close()
        return

    deployment = os.getenv("AZURE_OPENAI_EMBED_DEPLOYMENT")
    if not deployment:
        sys.exit("AZURE_OPENAI_EMBED_DEPLOYMENT가 .env에 없음 (예: emb-small)")

    #3. 임베딩 (실패하면 여기서 멈춤, DB는 그대로)
    client = make_openai_client()
    vectors = embed_all(client, deployment, [r["content"] for r in records])
    client.close()
    for record, vector in zip(records, vectors):
        record["embedding"] = vector

    #4. DB 저장 (같은 원본·모델 버전 줄을 지우고 새로 넣기)
    replace_paragraphs(conn, SOURCE, model_version, records)
    conn.close()
    print(f"끝: place_paragraph에 {len(records)}줄 저장 (원본 {SOURCE}, 모델 버전 {model_version})")


## 실행
if __name__ == "__main__":
    main()
