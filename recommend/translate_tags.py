### 추천 태그 영어 번역 (LLM 초안) ###
# 한국어 태그의 영어 표기(tags_en)를 채우기 위한 단계 (영어 화면의 칩 이름용)
# DB에는 쓰지 않음, tags.csv만 고침

'''
흐름
  1. recommend/tags.csv에서 태그가 있고 tags_en이 비어 있는 줄을 읽음
  2. 장소마다 Azure OpenAI(chat 모델)에게 한국어 태그를 영어로 옮기게 함 (장소 이름과 근거 문장을 같이 줌)
  3. tags_en 칸에 ", "로 이어 붙여 저장 (reviewed_en: false)
  → 사람이 파일을 열어 영어를 검수하고 reviewed_en을 true로 바꿈
  → embed_tags.py가 reviewed_en: true인 줄의 tags_en만 DB(place_axis_tags.tags_en)에 넣음

규칙
  - tags_en[i]는 tags[i]의 영어 표기 (같은 개수, 같은 순서). 개수가 다르면 비워 둠 → 다음 실행 때 다시 시도
  - tags_en이 이미 있는 줄은 건너뜀 (검수한 영어를 덮어쓰지 않게). 다시 번역하려면 그 줄의 tags_en을 비우고 실행
  - 자동 검사에서 걸린 내용은 warnings에 "[영어] ..."로 남김 → 검수할 때 먼저 볼 곳
  - 같은 한국어 태그는 모든 장소에서 같은 영어로 나옴. 먼저 정해진 번역을 용어집으로 삼아 GPT에게 알려 주고, 답이 달라도 코드가 용어집의 영어로 바꿈
    (한 태그를 고치려면 tags.csv에서 그 태그의 영어를 모두 찾아 바꿈)
  - 추천 점수·임베딩은 한국어 태그 기준 그대로. 영어는 칩 이름에만 쓰임

접속
  - Azure OpenAI: .env의 AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_KEY, AZURE_OPENAI_CHAT_DEPLOYMENT (DB 접속 없음)

실행
  python recommend/translate_tags.py --dry-run     # 대상 장소 수만 출력 (GPT 호출·파일 저장 없음)
  python recommend/translate_tags.py --limit 3     # 앞 3곳만 번역 (결과 먼저 보기)
  python recommend/translate_tags.py               # 전체 실행
'''

import argparse
import csv
import json
import os
import re
import sys
import time
from pathlib import Path

import httpx
from dotenv import load_dotenv


## 설정
API_VERSION = "2024-10-21"                    # Azure OpenAI REST API 형식 버전 (모델 버전 아님)
CALL_INTERVAL = 1                             # 1초 간격
MAX_RETRY = 5                                 # 429 -> 다시 시도할 횟수
RETRY_WAIT = 10                               # 429 -> retry까지 쉬는 시간
TEMPERATURE = 0                               # 0 = 같은 질문에 최대한 같은 답
SAVE_EVERY = 20                               # 장소 몇 곳마다 파일에 저장할지 (중간에 멈춰도 여기까지는 남음)
TAGS_FILE = Path(__file__).parent / "tags.csv"
CSV_COLUMNS = ["place_id", "place_name", "axis", "tags", "tags_en", "evidence", "warnings", "reviewed", "reviewed_en"]
HANGUL = re.compile(r"[ㄱ-ㆎ가-힣]")   # 영어 태그에 한글이 남았는지 검사용


# 1. tags.csv 읽기 / 쓰기
def split_tags(text):
    '''"개화기, 1885년" → ["개화기", "1885년"]'''
    return [tag.strip() for tag in (text or "").split(",") if tag.strip()]


def load_rows():
    '''
    → tags.csv의 모든 줄 (dict 목록, 파일 순서 그대로)
    예전 파일(tags_en, reviewed_en 칸이 없음)이면 빈 값으로 채움 → 저장할 때 칸이 새로 생김
    '''
    if not TAGS_FILE.exists():
        sys.exit(f"{TAGS_FILE}이 없음")
    with open(TAGS_FILE, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row.setdefault("tags_en", "")
        row.setdefault("reviewed_en", "false")
        row["tags_en"] = row["tags_en"] or ""
        row["reviewed_en"] = row["reviewed_en"] or "false"
    return rows


def save_rows(rows):
    '''
    tags.csv를 통째로 다시 씀. 임시 파일에 먼저 쓰고 바꿔치기 → 쓰다가 멈춰도 원래 파일은 그대로
    '''
    temp = TAGS_FILE.with_suffix(".csv.tmp")
    with open(temp, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temp, TAGS_FILE)


# 2. 번역할 줄 고르기
def todo_places(rows):
    '''
    → [(place_id, place_name, [번역할 줄(dict), ...]), ...] (파일에 나온 순서)
    번역할 줄 = 태그가 있고 tags_en이 비어 있는 줄. 줄은 rows 안의 dict 그대로라 고치면 rows에 반영됨
    '''
    places = {}
    for row in rows:
        if split_tags(row["tags"]) and not row["tags_en"].strip():
            key = row["place_id"]
            if key not in places:
                places[key] = (key, row["place_name"], [])
            places[key][2].append(row)
    return list(places.values())


# 3. GPT에게 보낼 질문 만들기
SYSTEM_PROMPT = """너는 서울 역사 장소의 추천 태그를 영어로 옮기는 번역가다. 영어권 관광객이 앱 화면의 버튼(칩)에서 읽는 글자다.

규칙
- 한국어 태그를 같은 개수, 같은 순서로 영어로 옮긴다. 하나도 빼거나 합치거나 덧붙이지 않는다.
- 짧은 명사구로 쓴다 (예: 개화기 → Enlightenment era, 붉은 벽돌 → Red brick). 설명하는 문장으로 풀어 쓰지 않는다.
- 단어마다 첫 글자를 대문자로 쓴다 (예: 붉은 벽돌 → Red Brick, 대한제국 → Korean Empire).
- 고유명사와 건축·불교·유교 용어는 영어권에서 통하는 표기가 있으면 그것을 쓰고, 없으면 로마자 표기에 짧은 뜻을 붙인다. 로마자만 단독으로 쓰지 않는다 (예: 황궁우 → Hwanggungu Hall, 잡상 → Japsang Roof Figurines).
- [이미 정한 번역]에 있는 태그는 반드시 그 영어를 그대로 쓴다. 같은 한국어 태그는 모든 장소에서 같은 영어여야 한다.
- 한글을 영어 글자 사이에 남기지 않는다. 태그 안에 쉼표(,)를 쓰지 않는다.
- 같은 축 안에서 서로 다른 한국어 태그는 서로 다른 영어로 옮긴다.
- [근거]는 태그가 어떤 뜻으로 쓰였는지 알려 주는 참고 글이다. 번역은 태그만 한다.
- 답은 [답 형식]과 같은 JSON만 쓴다."""


def build_messages(place_name, targets, glossary):
    '''
    장소 하나의 번역할 줄들 → GPT에게 보낼 메시지 [규칙, 질문]
    답 형식은 번역할 축만 (태그가 빈 축은 묻지 않음)
    glossary에 이미 있는 태그는 [이미 정한 번역]으로 알려 줌 (같은 태그가 장소마다 다르게 번역되지 않게)
    '''
    tag_lines = "\n".join(
        f'- {row["axis"]}: {", ".join(split_tags(row["tags"]))}\n  근거: {row["evidence"]}' for row in targets
    )
    answer_format = json.dumps({row["axis"]: ["English tag"] for row in targets}, ensure_ascii=False, indent=2)
    known = {tag: glossary[tag] for row in targets for tag in split_tags(row["tags"]) if tag in glossary}
    known_lines = "\n".join(f"- {ko} → {en}" for ko, en in known.items()) or "(없음)"
    question = (
        f"[장소] {place_name}\n\n[번역할 태그]\n{tag_lines}\n\n"
        f"[이미 정한 번역]\n{known_lines}\n\n[답 형식]\n{answer_format}"
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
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
    body = {"messages": messages, "response_format": {"type": "json_object"}, "temperature": TEMPERATURE}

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


# 5. 용어집 (같은 한국어 태그 → 같은 영어)
def build_glossary(rows):
    '''
    → {한국어 태그: 영어 태그}
    이미 영어가 채워진 줄에서 모음 (개수가 맞는 줄만). 같은 태그가 둘이면 파일에서 먼저 나온 것
    '''
    glossary = {}
    for row in rows:
        korean, english = split_tags(row["tags"]), split_tags(row["tags_en"])
        if korean and len(korean) == len(english):
            for ko, en in zip(korean, english):
                glossary.setdefault(ko, en)
    return glossary


def check_answer(answer, targets, glossary):
    '''
    GPT 답 → {줄의 axis: {"tags_en": [...], "warnings": [...]}}
    JSON이 아니면 None → 그 장소는 건너뜀
    용어집에 있는 태그는 GPT가 뭐라고 답했든 용어집의 영어로 바꿈 (프롬프트만 믿지 않고 코드로 맞춤)
    개수가 한국어와 다르면 tags_en을 비움 (짝이 안 맞는 영어를 DB에 넣지 않게) → 다음 실행 때 다시 시도
    그 밖의 문제(한글이 남음, 쉼표, 같은 영어가 둘)는 tags_en은 두고 warnings만 남김 → 검수할 때 고침
    '''
    try:
        data = json.loads(answer)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None

    result = {}
    for row in targets:
        axis = row["axis"]
        korean = split_tags(row["tags"])
        raw = data.get(axis)
        english = [t.strip() for t in raw if isinstance(t, str) and t.strip()] if isinstance(raw, list) else []
        warnings = []

        if len(english) != len(korean):
            warnings.append(f"[영어] 개수가 한국어와 다름 (한국어 {len(korean)}개, 영어 {len(english)}개) → 비워 둠")
            english = []
        else:
            english = [glossary.get(ko, en) for ko, en in zip(korean, english)]
            if any(HANGUL.search(t) for t in english):
                warnings.append("[영어] 한글이 섞여 있음")
            if any("," in t for t in english):
                warnings.append("[영어] 태그 안에 쉼표가 있음 (CSV에서 태그가 갈라짐)")
            if len({t.lower() for t in english}) != len(english):
                warnings.append("[영어] 같은 영어 태그가 둘 이상")

        result[axis] = {"tags_en": english, "warnings": warnings}
    return result


def apply_result(targets, result):
    '''검사를 마친 결과를 줄(dict)에 적음. 영어 경고는 기존 warnings 뒤에 " / "로 이어 붙임'''
    for row in targets:
        item = result[row["axis"]]
        row["tags_en"] = ", ".join(item["tags_en"])
        row["reviewed_en"] = "false"   # 영어는 아직 검수 전 (한국어 reviewed와 따로)
        if item["warnings"]:
            old = (row["warnings"] or "").strip()
            row["warnings"] = " / ".join(([old] if old else []) + item["warnings"])


def parse_args():
    parser = argparse.ArgumentParser(description="tags.csv 한국어 태그 → Azure OpenAI → 영어 태그(tags_en) 초안")
    parser.add_argument("--dry-run", action="store_true", help="대상 장소 수만 출력 (GPT 호출·파일 저장 없음)")
    parser.add_argument("--limit", type=int, default=None, help="앞에서부터 이 수만큼의 장소만 번역")
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()

    #1. tags.csv 읽기, 번역할 장소 고르기
    rows = load_rows()
    places = todo_places(rows)
    if args.limit is not None:
        places = places[: args.limit]
    target_rows = sum(len(targets) for _, _, targets in places)
    print(f"줄 {len(rows)}개 중 번역할 장소 {len(places)}곳 ({target_rows}줄)")

    #--dry-run이면 장소 수만 출력
    if args.dry_run:
        for place_id, place_name, targets in places[:10]:
            print(f"  place_id={place_id} {place_name} ({', '.join(row['axis'] for row in targets)})")
        if len(places) > 10:
            print(f"  ... 외 {len(places) - 10}곳")
        return

    glossary = build_glossary(rows)   # 이미 번역된 줄이 있으면 거기서 시작 (이어서 돌려도 용어가 같게)
    deployment = os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT")
    if not deployment:
        sys.exit("AZURE_OPENAI_CHAT_DEPLOYMENT가 .env에 없음 (예: chat-mini)")
    client = make_chat_client()
    new_count = 0     # 번역해서 저장한 장소 수
    warn_count = 0    # 그중 경고가 있는 장소 수
    fail_count = 0    # 실패해서 건너뛴 장소 수

    try:
        for place_id, place_name, targets in places:
            #2. 질문 만들기 → GPT
            time.sleep(CALL_INTERVAL)
            answer = ask_gpt(client, deployment, build_messages(place_name, targets, glossary))
            if answer is None:
                print(f"[건너뜀] GPT 호출 실패: place_id={place_id} {place_name}")
                fail_count += 1
                continue

            #3. 답 검사 → 줄에 적기
            result = check_answer(answer, targets, glossary)
            if result is None:
                print(f"[건너뜀] JSON이 아닌 답: place_id={place_id} {place_name}")
                fail_count += 1
                continue

            apply_result(targets, result)
            glossary.update({k: v for k, v in build_glossary(targets).items() if k not in glossary})   # 새로 정해진 번역을 용어집에
            warnings = sum(len(item["warnings"]) for item in result.values())
            new_count += 1
            if warnings:
                warn_count += 1
            print(f"[번역 {new_count}] place_id={place_id} {place_name} 경고 {warnings}개")

            #4. 몇 곳마다 파일에 저장
            if new_count % SAVE_EVERY == 0:
                save_rows(rows)
    finally:
        # 중간에 멈추거나(Ctrl+C) 오류가 나도 여기까지 번역한 것은 저장
        client.close()
        save_rows(rows)

    print(f"끝: 번역 {new_count}곳 (경고 있는 곳 {warn_count}곳), 건너뜀 {fail_count}곳 → {TAGS_FILE.name}")


## 실행
if __name__ == "__main__":
    main()
