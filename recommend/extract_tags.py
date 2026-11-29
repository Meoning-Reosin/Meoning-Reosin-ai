### 추천 축별 태그, 근거 뽑기 (LLM 초안) ###
# 장소 해설 추가·수정 때만 다시 실행
# DB의 place_axis_tags를 채우기 위한 1단계 (태그 초안 파일만 만듦, DB에는 쓰지 않음)

'''
흐름
  1. DB에서 추천 축(axes)과 장소 해설(place_scripts)을 읽음
  2. 장소마다 Azure OpenAI(chat 모델)에게 축별 태그와 근거 문장을 뽑게 함
  3. recommend/tags/{place_id}.json 으로 저장 (reviewed: false)
  → 사람이 파일을 열어 검수하고 reviewed를 true로 바꿈
  → 다음 단계 스크립트가 reviewed: true 파일만 임베딩해서 DB(place_axis_tags)에 넣음

접속
  - DB: .env의 DATABASE_URL (axes, place_scripts 읽기 권한)
  - Azure OpenAI: .env의 AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_KEY, AZURE_OPENAI_CHAT_DEPLOYMENT

  이미 파일이 있는 장소는 건너뜀 (검수한 내용을 덮어쓰지 않게)

실행
  python recommend/extract_tags.py            # 실제 실행
  python recommend/extract_tags.py --dry-run  # 대상 장소 목록만 출력 (GPT 호출·파일 저장 없음)
'''

import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx
import psycopg
from dotenv import load_dotenv


## 설정
API_VERSION = "2024-10-21"                    # Azure OpenAI REST API 형식 버전 (모델 버전 아님)
CALL_INTERVAL = 1                             # 1초 간격
MAX_RETRY = 5                                 # 429 -> 다시 시도할 횟수
RETRY_WAIT = 10                               # 429 -> retry까지 쉬는 시간
TAGS_DIR = Path(__file__).parent / "tags"     # 결과 파일 폴더 (recommend/tags/)
MAX_TAGS = 3                                  # 축마다 태그 최대 개수


# 1. DB 읽기

#axes 테이블
SELECT_AXES = """
    SELECT axis_id, key, name_ko, description_ko
    FROM axes
    ORDER BY axis_id
"""

#place_scripts 테이블
SELECT_SCRIPTS = """
    SELECT place_id, content_ko
    FROM place_scripts
    ORDER BY place_id
"""

#DB에서 받은 값을 dict로 변환
def load_axes(conn):
    '''
    → [{"axis_id", "key", "name_ko", "description_ko"}, ...]
    축이 늘어도 axes 표에 줄만 추가하면 됨 (코드 수정 없음)
    '''
    with conn.cursor() as cur:
        cur.execute(SELECT_AXES)
        return [
            {"axis_id": axis_id, "key": key, "name_ko": name_ko, "description_ko": description_ko}
            for axis_id, key, name_ko, description_ko in cur.fetchall()
        ]

#해설 읽기
def load_scripts(conn):
    '''
    → [(place_id, content_ko), ...]
    '''
    with conn.cursor() as cur:
        cur.execute(SELECT_SCRIPTS)
        return cur.fetchall()

# DB 접속
def connect_db():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        sys.exit("DATABASE_URL이 .env에 없음")
    return psycopg.connect(database_url)


# 2. 이어하기: 이미 파일이 있는 장소는 빼기 
def tag_path(place_id):
    '''장소 하나의 결과 파일 경로 → recommend/tags/{place_id}.json'''
    return TAGS_DIR / f"{place_id}.json"

# 아직 안 한 장소만 남기기
def filter_todo(scripts):
    '''
    → 아직 파일이 없는 장소만 [(place_id, content_ko), ...]
    파일이 있으면 검수 중이거나 검수가 끝난 것 → 덮어쓰지 않음
    해설이 바뀌어서 다시 뽑고 싶으면 그 장소 파일을 지우고 실행
    '''
    return [(place_id, content) for place_id, content in scripts if not tag_path(place_id).exists()]


# 3. GPT에게 보낼 질문 만들기
# 규칙 (모든 장소에 똑같이 보냄)
SYSTEM_PROMPT = """너는 서울 역사 장소의 해설을 읽고, 장소 추천에 쓸 태그를 뽑는 도우미다.

규칙
- 해설에 적힌 내용만 쓴다. 해설에 없는 사실은 지어내지 않는다.
- evidence는 해설의 문장을 고치지 않고 그대로 옮긴다.
- 축에 맞는 내용이 해설에 없으면 tags는 [], evidence는 ""로 둔다.
- 태그는 짧은 명사로 쓴다 (예: 개화기, 붉은 벽돌, 감리교 선교). 축마다 최대 {max_tags}개.
- 답은 [답 형식]과 같은 JSON만 쓴다."""


def build_messages(axes, content):
    '''
    축 목록 + 해설 하나 → GPT에게 보낼 메시지 [규칙, 질문]
    답 형식도 axes에서 만듦 → 축이 늘면 답 형식도 같이 늘어남
    '''
    axis_lines = "\n".join(f'- {a["key"]} ({a["name_ko"]}): {a["description_ko"]}' for a in axes)
    answer_format = json.dumps(
        {a["key"]: {"tags": ["태그"], "evidence": "근거 문장"} for a in axes},
        ensure_ascii=False,
        indent=2,
    )
    question = f"[축]\n{axis_lines}\n\n[답 형식]\n{answer_format}\n\n[해설]\n{content}"

    return [
        {"role": "system", "content": SYSTEM_PROMPT.format(max_tags=MAX_TAGS)},
        {"role": "user", "content": question},
    ]


# 4. GPT 호출
def ask_gpt(client, deployment, messages):
    '''
    → GPT 답 (JSON 모양의 글자), 실패하면 None
    response_format json_object: 답을 JSON으로만 받음
    '''
    url = f"/openai/deployments/{deployment}/chat/completions"
    params = {"api-version": API_VERSION}
    body = {"messages": messages, "response_format": {"type": "json_object"}}

    for _ in range(MAX_RETRY):
        try:
            response = client.post(url, params=params, json=body)
        except httpx.RequestError as e:   # 연결 끊김, 시간 초과
            print(f"   연결 실패 ({type(e).__name__}), {RETRY_WAIT}초 뒤 다시")
            time.sleep(RETRY_WAIT)
            continue

        #너무 많은 요청(429)면 쉬고 다시
        if response.status_code == 429:
            time.sleep(RETRY_WAIT)
            continue
        if response.status_code == 200:
            return response.json()["choices"][0]["message"]["content"]
        #그 외 실패
        print(f"   실패 ({response.status_code}): {response.text[:150]}")
        return None

    return None


# Azure OpenAI 클라이언트
def make_chat_client():
    endpoint = os.getenv("AZURE_OPENAI_ENDPOINT")
    key = os.getenv("AZURE_OPENAI_KEY")
    if not endpoint or not key:
        sys.exit("AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_KEY가 .env에 없음")

    headers = {"api-key": key, "Content-Type": "application/json"}
    return httpx.Client(base_url=endpoint.rstrip("/"), headers=headers, timeout=60)


# 5. GPT 답 검사
def in_text(part, whole):
    '''part가 whole 안에 그대로 있는지 (띄어쓰기·줄바꿈 차이는 무시)'''
    return " ".join(part.split()) in " ".join(whole.split())


def check_answer(answer, axes, content):
    '''
    GPT 답 → ({축 key: {"tags", "evidence"}}, [경고, ...])
    JSON이 아니면 (None, []) → 그 장소는 건너뜀
    축이 빠졌거나 근거가 해설에 없으면 경고를 남김 → 검수할 때 먼저 볼 곳
    '''
    try:
        data = json.loads(answer)
    except json.JSONDecodeError:
        return None, []
    if not isinstance(data, dict):
        return None, []

    result = {}
    warnings = []
    for axis in axes:
        key = axis["key"]
        item = data.get(key)
        if not isinstance(item, dict):
            warnings.append(f"{key}: 답에 없음 → 빈 값으로 둠")
            item = {}

        # 태그: 글자만, 앞뒤 공백 제거, 최대 MAX_TAGS개
        raw_tags = item.get("tags")
        if not isinstance(raw_tags, list):
            raw_tags = []
        tags = [t.strip() for t in raw_tags if isinstance(t, str) and t.strip()][:MAX_TAGS]

        # 근거: 글자가 아니면 빈 값
        evidence = item.get("evidence")
        evidence = evidence.strip() if isinstance(evidence, str) else ""

        if tags and not evidence:
            warnings.append(f"{key}: 태그는 있는데 근거가 없음")
        if evidence and not in_text(evidence, content):
            warnings.append(f"{key}: 근거 문장이 해설에 그대로 없음 (지어냈는지 확인)")

        result[key] = {"tags": tags, "evidence": evidence}

    return result, warnings


# 6. 파일 저장
def save_tags(place_id, axes_result, warnings):
    '''
    recommend/tags/{place_id}.json 으로 저장 (reviewed: false)
    사람이 검수한 뒤 reviewed를 true로 바꾸고, 다 본 경고는 지움
    '''
    TAGS_DIR.mkdir(exist_ok=True)
    record = {"place_id": place_id, "reviewed": False, "warnings": warnings, "axes": axes_result}
    with open(tag_path(place_id), "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
        f.write("\n")


def parse_args():
    parser = argparse.ArgumentParser(description="place_scripts 해설 → Azure OpenAI → 축별 태그·근거 → recommend/tags/{place_id}.json")
    parser.add_argument("--dry-run", action="store_true", help="대상 장소 목록만 출력 (GPT 호출·파일 저장 없음)")
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()

    #1. DB에서 축과 해설 읽기 (다 읽으면 바로 닫음)
    conn = connect_db()
    axes = load_axes(conn)
    scripts = load_scripts(conn)
    conn.close()
    if not axes:
        sys.exit("axes 표가 비어 있음 (시대·건물·종교를 먼저 넣어야 함)")

    #2. 이미 파일이 있는 장소는 빼기
    todo = filter_todo(scripts)
    print(f"축 {len(axes)}개, 해설 {len(scripts)}곳 중 새로 뽑을 장소 {len(todo)}곳")

    #--dry-run이면 목록만 출력
    if args.dry_run:
        for place_id, content in todo:
            print(f"  place_id={place_id} 해설 {len(content or '')}자")
        return

    deployment = os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT")
    if not deployment:
        sys.exit("AZURE_OPENAI_CHAT_DEPLOYMENT가 .env에 없음 (예: chat-mini)")
    client = make_chat_client()
    new_count = 0     # 이번 실행에서 새로 저장한 장소 수
    warn_count = 0    # 그중 경고가 있는 장소 수
    fail_count = 0    # 실패해서 건너뛴 장소 수

    for place_id, content in todo:
        if not content or not content.strip():
            print(f"[건너뜀] 해설이 비어 있음: place_id={place_id}")
            fail_count += 1
            continue

        #3. 질문 만들기 → GPT
        time.sleep(CALL_INTERVAL)
        answer = ask_gpt(client, deployment, build_messages(axes, content))
        if answer is None:
            print(f"[건너뜀] GPT 호출 실패: place_id={place_id}")
            fail_count += 1
            continue

        #4. 답 검사 → 파일 저장
        axes_result, warnings = check_answer(answer, axes, content)
        if axes_result is None:
            print(f"[건너뜀] JSON이 아닌 답: place_id={place_id}")
            fail_count += 1
            continue

        save_tags(place_id, axes_result, warnings)
        new_count += 1
        if warnings:
            warn_count += 1
        print(f"[새로 {new_count}] place_id={place_id} 경고 {len(warnings)}개")

    client.close()
    print(f"끝: 새로 저장 {new_count}곳 (경고 있는 곳 {warn_count}곳), 건너뜀 {fail_count}곳")


## 실행
if __name__ == "__main__":
    main()
