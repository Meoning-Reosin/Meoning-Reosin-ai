# 연결 설명 (RAG)

추천 장소가 지금 장소와 왜 이어지는지 설명할 때 쓸 근거 문단을 만들어 DB(`place_paragraph`)에 저장합니다.
설명을 만드는 코드는 백엔드 `app/recommendations/`에 있습니다.

## 실행 전 준비

- DB에 `place_paragraph` 테이블이 있어야 합니다. (백엔드 마이그레이션 `0002`)
- `place_scripts`에 한국어 해설이 있어야 합니다.
- `.env`에 `DATABASE_URL`과 Azure OpenAI 설정을 채웁니다.
- `EMBED_MODEL_VERSION`은 백엔드 설정과 똑같이 맞춥니다.

## 실행

```bash
python description/load_paragraphs.py --dry-run  # 장소별 문단 수 확인
python description/load_paragraphs.py
```

해설이 바뀌거나 임베딩 모델을 바꾸면 다시 실행합니다. 같은 모델 버전의 문단은 새 내용으로 교체됩니다.

## 동작 방식

1. 해설을 문장으로 나눕니다.
2. 이웃 문장을 합쳐 문단으로 만듭니다. (`RAG_PARAGRAPH_MAX_CHARS`, 기본 200자)
3. 문단을 임베딩해 DB에 저장합니다.

백엔드는 이 문단을 근거로 설명을 만들고, 실패하면 장소 해설의 첫 문장을 대신 보여줍니다.
