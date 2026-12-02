# description — 연결 설명(RAG)용 근거 문단 만들기

추천된 장소 카드에서 "지금 장소와 왜 이어지는지"를 설명할 때 근거가 되는 문단을 만들어 DB에 넣는 곳입니다.
설명을 만드는 코드(문단 검색, 프롬프트, LLM 호출, 검증)는 이 레포가 아니라 **백엔드**(`app/recommendations/`)에 있습니다.

## 전체 흐름

```
[이 레포] description/load_paragraphs.py
  DB place_scripts(해설) → 문장 나누기 → 글자 수 상한 안에서 합쳐 문단 → 임베딩 → DB place_paragraph

[백엔드] API 19 (두 장소의 연결 설명)
  place_paragraph에서 근거 문단 검색 → 프롬프트 → Azure OpenAI → 검증
  → 통과하면 설명 + 출처, 실패하면 다음 장소 해설의 첫 문장 (is_fallback=true)
```

## load_paragraphs.py

| 하는 일 | 설명 |
|---|---|
| 읽기 | `place_scripts`의 한국어 해설 (`language = 'ko'`, 해설 글은 `content` 컬럼). SQL 한 곳이라 나중에 장소 소개로 바꾸면 이 SQL과 `SOURCE`만 고침 |
| 쪼개기 | 마침표·물음표·느낌표 뒤 공백, 줄바꿈에서 문장을 나눔 → 이웃 문장을 `RAG_PARAGRAPH_MAX_CHARS` 안에서 합침. 한 문장이 상한보다 길어도 문장 중간은 자르지 않음 |
| 임베딩 | Azure OpenAI 임베딩(1536차원), 길이 1로 정규화 |
| 저장 | 같은 `source`·`model_version` 줄을 모두 지우고 새로 넣음 (한 묶음. 중간에 실패하면 DB는 예전 그대로) |

```bash
python description/load_paragraphs.py --dry-run   # 장소별 문단 수만 출력 (임베딩 호출·DB 저장 없음)
python description/load_paragraphs.py             # 실제 실행
```

언제 다시 돌리나: 장소 해설이 추가·수정됐을 때, 임베딩 모델(`EMBED_MODEL_VERSION`)을 바꿨을 때.

### 설정 (.env)

| 이름 | 뜻 |
|---|---|
| `DATABASE_URL` | `place_scripts`, `places` 읽기 + `place_paragraph` 쓰기 권한이 있는 계정 |
| `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_KEY` | Azure OpenAI 접속 |
| `AZURE_OPENAI_EMBED_DEPLOYMENT` | 임베딩 모델 배포 이름 |
| `EMBED_MODEL_VERSION` | DB `model_version`에 들어감. **백엔드의 같은 이름 설정과 같아야** 검색에서 비교됨 |
| `RAG_PARAGRAPH_MAX_CHARS` | 한 문단의 글자 수 상한 (기본 200) |

## DB 테이블 place_paragraph

| 컬럼 | 뜻 |
|---|---|
| `paragraph_id` | PK. DB가 붙임 (스크립트를 다시 돌리면 바뀜. 설명 요청 안에서만 쓰는 번호) |
| `place_id` | FK → places |
| `source` | `script`(해설) / `intro`(장소 소개) |
| `seq` | 그 장소 안의 문단 순서 (1부터) |
| `content_ko` | 근거 문단 (한국어) |
| `model_version` | 임베딩 모델 이름 |
| `embedding` | `vector(1536)`, 길이 1 |
| `created_at` | 만든 시각 |

`UNIQUE(place_id, source, seq, model_version)`. 이 스크립트가 쓰고, 백엔드는 읽기만 합니다.
테이블은 백엔드 레포의 마이그레이션(`alembic/versions/0002_app_tables.py`)이 만듭니다.
실제 DB에 처음 돌리기 전에 그 마이그레이션이 적용됐는지 확인하고, 처음에는 `--dry-run`부터 돌리세요.

## 백엔드 쪽 코드

설명을 만드는 코드는 백엔드 레포 PR #37에 있습니다 (`app/recommendations/`).
- 새 파일: `paragraphs.py`(문단 검색), `azure_openai.py`, `prompt.py`, `validator.py`, `explainer.py`와 테스트
- API 19에 칩 값(`chip_axis`, `chip_tag`)을 선택 파라미터로 받음 → 프론트·API 명세서도 같이 고쳐야 함
