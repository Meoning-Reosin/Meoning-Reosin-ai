# 혐오 표현 판정

닉네임과 챗봇 질문에 혐오 표현이 있는지 판정하는 서버입니다. 공개 모델 [`smilegate-ai/kor_unsmile`](https://huggingface.co/smilegate-ai/kor_unsmile)을 파인튜닝해 ONNX INT8로 만들어 Azure Container Apps(ACA)에 올립니다.
백엔드(`app/moderation/client.py`)가 이 서버를 부릅니다.

## 모델 파일 받기

레포 루트에서 실행합니다.

```bash
az login
az storage blob download-batch --account-name stmeoningreosindev --auth-mode login \
  -s models --pattern "moderation/kor_unsmile_int8_v2/*" -d ./tmp
mkdir -p moderation/models && cp ./tmp/moderation/kor_unsmile_int8_v2/* moderation/models/
```

## 테스트와 로컬 실행

```bash
cd moderation
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests
MODEL_DIR=models MODEL_FIELDS=nickname,chat uvicorn app:app --port 8100
```

로컬 백엔드에서 쓰려면 백엔드 `.env`에 `MODERATION_URL=http://127.0.0.1:8100/moderate`를 넣습니다.

## 배포

모델 파일을 받은 뒤 레포 루트에서 실행합니다. `<새 버전>`은 기존과 다른 이름으로 바꿉니다.

```bash
az acr build -r acrmeoningreosin -t storywalk-moderation:<새 버전> moderation/
az containerapp update -n ca-meoningreosin-moderation -g rg-meoningreosin-dev \
  --image acrmeoningreosin.azurecr.io/storywalk-moderation:<새 버전>
```

## 모델을 바꿀 때

```bash
python -m pip install -r moderation/requirements-export.txt
python moderation/export_onnx.py --version v2 --model-dir <파인튜닝 모델 폴더> \
  --thresholds moderation/thresholds/kor_unsmile_int8_v2.json --out moderation/models
```

만든 파일 3개는 Blob `models/moderation/kor_unsmile_int8_<버전>/`에 올립니다.

## 현재(v2) 판정 기준

| 항목 | 내용 |
| --- | --- |
| 모델 버전 | `kor_unsmile_int8_v2` |
| 입력 | `POST /moderate` `{"text": str, "field": str \| null}` |
| 출력 | `{"blocked": bool, "labels": list, "score": float \| null, "model_version": str}` |
| 차단 | 혐오 종류 9개 중 하나라도 기준값(`thresholds/`) 이상 |
| 검사 대상 | 닉네임(`nickname`), 챗봇 질문(`chat`). `MODEL_FIELDS` 환경 변수로 설정 |
| 모델을 못 읽을 때 | 503. 백엔드는 금칙어 목록만으로 판정 |

## 주의

- 모델 파일과 학습·평가 데이터는 레포에 올리지 않습니다.

## 출처·라이선스

| 자료 | 라이선스 |
| --- | --- |
| `smilegate-ai/kor_unsmile` 모델 (Smilegate AI) | Apache 2.0 |
| UnSmile 데이터 (Smilegate AI) | CC BY-NC-ND 4.0 (비상업) |
| [KOLD](https://github.com/boychaboy/KOLD) (파인튜닝에 쓴 혐오 표현 데이터) | 명시된 라이선스 없음. 걸러내기 용도로만 사용 |
| KcBERT (`beomi/kcbert-base`, 바탕 모델) | 모델 카드 참고 |

파인튜닝 모델은 비상업 데이터로 학습해 이 프로젝트 안에서만 쓰고 공개 배포하지 않습니다.
