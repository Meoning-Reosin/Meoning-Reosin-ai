# 추천 태그

장소 해설에서 태그와 근거를 뽑고, 사람이 검수한 뒤 DB(`place_axis_tags`)에 저장합니다.

## 실행 전 준비

- DB에 `place_axis_tags.tags_en` 칸이 있어야 합니다. 없으면 백엔드에서 마이그레이션(`alembic upgrade head`)을 먼저 실행합니다. (백엔드 마이그레이션 `0007`)
- `places`와 `place_scripts`(한국어 해설)에 장소가 있어야 합니다.
- `.env`에 `DATABASE_URL`과 Azure OpenAI 설정을 채웁니다.

## 실행 순서

```bash
# 1. 태그·근거 초안 만들기 → 검수 후 reviewed를 true로
python recommend/extract_tags.py

# 2. 영어 태그 초안 만들기 → 검수 후 reviewed_en을 true로
python recommend/translate_tags.py

# 3. DB에 저장
python recommend/embed_tags.py
```


## 검수 규칙

검수 파일은 `recommend/tags.csv`이고, 장소의 축(시대·건물·종교)마다 한 줄입니다.

- `warnings`가 있는 줄을 먼저 확인하고, 다 본 줄은 `warnings`를 비웁니다.
- 태그가 여러 개면 쉼표로 구분합니다.
- `tags_en`은 `tags`와 개수와 순서가 같아야 합니다.
- 같은 한국어 태그는 모든 장소에서 같은 영어로 씁니다.
- 태그는 DB에서 직접 고치지 않고 이 파일에서 고칩니다.
- 엑셀에서는 **CSV UTF-8** 형식으로 저장합니다.

## 주의

- `tags.csv`는 레포에 올리지 않고 따로 보관합니다.
- `embed_tags.py`는 DB의 태그를 파일 내용으로 **전부 교체**합니다. 반드시 최신 전체 검수본으로 실행합니다.
- 이미 처리한 장소는 건너뜁니다. 다시 뽑으려면 그 장소의 줄을 지우고, 다시 번역하려면 `tags_en`을 비웁니다.
