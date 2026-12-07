# 추천 태그

장소 해설(`place_scripts`)을 읽어 추천 축(`axes`)마다 태그와 근거를 뽑고, 영어 표기를 붙이고, 사람이 검수한 뒤 DB(`place_axis_tags`)에 넣습니다.

```
extract_tags.py → tags.csv (reviewed: false) → 사람 검수 (reviewed: true)
                     ↓
          translate_tags.py → tags_en (reviewed_en: false) → 사람 검수 (reviewed_en: true) → embed_tags.py → DB
```

| 파일 | 하는 일 |
| --- | --- |
| `extract_tags.py` | 장소 해설 → LLM → `tags.csv` 초안 (이미 있는 장소는 건너뜀) |
| `translate_tags.py` | 한국어 태그 → LLM → 영어 태그(`tags_en`) 초안. DB 접속 없음 |
| `tags.csv` | 장소·축별 태그, 영어 태그, 근거 (사람이 검수) |
| `embed_tags.py` | 검수된 줄 → 임베딩·축 점수 → DB |

영어 태그는 영어 화면의 칩 이름으로만 쓰입니다. 추천 점수·임베딩은 한국어 태그 기준이고, 칩을 눌렀을 때 서버로 돌아오는 값도 한국어 태그입니다.

## 실행

장소 해설이 추가·수정되면 초안을 만들고, 영어를 붙이고, 검수가 끝나면 DB에 넣습니다.

```bash
python recommend/extract_tags.py --dry-run     # 대상만 확인
python recommend/extract_tags.py

python recommend/translate_tags.py --dry-run   # 영어를 붙일 장소 수만 확인
python recommend/translate_tags.py --limit 3   # 앞 3곳만 번역해서 품질 먼저 보기
python recommend/translate_tags.py

python recommend/embed_tags.py --dry-run       # 넣을 줄만 확인
python recommend/embed_tags.py
```

`translate_tags.py`는 DB 없이 Azure OpenAI 설정(`AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_KEY`, `AZURE_OPENAI_CHAT_DEPLOYMENT`)만 있으면 됩니다.

`embed_tags.py`는 `reviewed`가 `true`이고 태그가 있는 줄만 DB에 넣습니다. 영어 태그는 `reviewed_en`이 `true`인 줄만 함께 넣고, 아니면 빈 값으로 넣습니다(영어 화면에서 한국어 태그로 보임). 실행할 때마다 같은 모델 버전의 줄을 모두 지우고 새로 넣으므로, 파일에서 고치거나 비운 줄이 DB에도 그대로 반영됩니다.

> **주의:** `tags.csv`는 레포에 올리지 않고 따로 보관합니다. `embed_tags.py`를 영어 태그(`tags_en`)가 없는 CSV로 돌리면 DB의 영어 태그가 비워지니, 반드시 영어 태그가 들어 있는 최신 검수본을 `recommend/tags.csv`로 두고 실행합니다.

## tags.csv 모양

한 줄 = 장소 하나의 축 하나입니다.

| place_id | place_name | axis | tags | tags_en | evidence | warnings | reviewed | reviewed_en |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 7 | 배재학당 | era | 개화기, 1885년 | Enlightenment Era, 1885 | 해설에서 그대로 옮긴 문장 | | true | true |
| 7 | 배재학당 | building | | | | | true | false |
| 1 | 환구단 | religion | 제사 | Ancestral Rite | 제사를 지낸 종교 시설이다. | 근거 문장이 해설에 그대로 없음 | false | false |

- `tags`: 여러 개면 쉼표로 구분합니다.
- `tags_en`: `tags`의 영어 표기입니다. **같은 개수, 같은 순서**로 쉼표로 구분합니다. 영어 태그 안에는 쉼표를 쓰지 않습니다.
- `warnings`: 자동 검사에서 걸린 내용입니다. 검수할 때 먼저 봅니다. 영어 검사에서 걸린 내용은 `[영어]`로 시작합니다.
- `reviewed`: 한국어 태그·근거의 검수 여부입니다.
- `reviewed_en`: 영어 태그의 검수 여부입니다. 한국어 `reviewed`와 따로 관리합니다.

## 검수 규칙

1. `warnings`가 있는 줄을 먼저 보고 `tags`, `evidence`를 고칩니다.
2. 다 본 줄은 `warnings`를 비우고 `reviewed`를 `true`로 바꿉니다.
3. 태그·근거는 항상 이 파일에서만 고칩니다. DB에서 직접 고치지 않습니다.
4. 해설이 바뀌어 다시 뽑으려면 그 장소의 줄을 모두 지우고 다시 실행합니다.
5. 엑셀로 열었다면 **CSV UTF-8** 형식으로 저장합니다. 다른 형식으로 저장하면 한글이 깨집니다.

### 영어 태그 검수

1. `translate_tags.py`가 채운 `tags_en`은 `reviewed_en: false`입니다. `[영어]` 경고가 있는 줄을 먼저 보고 고칩니다.
2. 영어 태그 개수가 한국어와 다르면 `embed_tags.py`가 멈춥니다. 개수를 맞춰 주세요.
3. **같은 한국어 태그는 모든 장소에서 같은 영어여야 합니다.** 번역을 바꿀 때는 그 태그의 영어를 `tags_en` 열 전체에서 찾아 바꿉니다. 이미 번역된 태그는 다음 번역에서도 그 영어가 그대로 쓰입니다.
4. 다 본 줄은 `reviewed_en`을 `true`로 바꿉니다. `true`인 줄만 DB에 들어갑니다.
5. 이미 `tags_en`이 있는 줄은 `translate_tags.py`가 건너뜁니다. 다시 번역하려면 그 줄의 `tags_en`을 비우고 실행합니다.
