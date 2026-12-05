# 닉네임 판정

닉네임에 특정 집단을 비하하는 표현이 있는지 판정합니다. 공개 모델 [`smilegate-ai/kor_unsmile`](https://huggingface.co/smilegate-ai/kor_unsmile)을 닉네임 데이터로 파인튜닝하고 ONNX INT8로 줄여 판정 서버로 띄웁니다. 백엔드(`app/moderation/client.py`의 `RemoteModerator`)가 이 서버를 부릅니다.

> 이 폴더는 AI 레포의 예외입니다. `app.py`·`moderation.py`·`Dockerfile`은 서비스 중에 ACA에서 실행되는 판정 서버입니다.

| 파일 | 하는 일 |
| --- | --- |
| `app.py` | 판정 서버 (`POST /moderate`, `GET /health`) |
| `moderation.py` | 판정 로직: 토크나이저 → ONNX 모델 → 혐오 종류별 기준값 비교 |
| `Dockerfile`, `requirements.txt` | 판정 서버 이미지 |
| `export_onnx.py`, `requirements-export.txt` | 모델 → ONNX INT8 + `tokenizer.json` + `model_meta.json` |
| `thresholds/` | 모델 버전별 기준값 9개 (`v1` 원본, `v2` 파인튜닝) |
| `tests/` | 가짜 모델로 도는 테스트 (모델 파일 없이 실행) |

## 실행

모델이 바뀔 때만 모델 파일을 다시 만듭니다. `--model-dir`를 빼면 원본 모델(v1)을 변환합니다.

```bash
python -m pip install -r moderation/requirements-export.txt
python moderation/export_onnx.py --version v2 --model-dir <파인튜닝 모델 폴더> \
  --thresholds moderation/thresholds/kor_unsmile_int8_v2.json --out moderation/models
```

판정 서버 로컬 실행과 테스트:

```bash
python -m pip install -r moderation/requirements.txt -r moderation/requirements-dev.txt
cd moderation
MODEL_DIR=models uvicorn app:app --port 8100
python -m pytest tests
```

백엔드 `.env`에 `MODERATION_URL=http://127.0.0.1:8100/moderate`를 넣으면 로컬 백엔드가 이 서버를 씁니다.

배포: Blob에서 모델 파일을 받아 이미지를 빌드하고 ACA 판정 앱(내부 ingress, 포트 8100)에 배포합니다. 백엔드는 다시 배포하지 않습니다.

```bash
az storage blob download-batch --account-name stmeoningreosindev --auth-mode login \
  -s models --pattern "moderation/kor_unsmile_int8_v2/*" -d ./tmp
mkdir -p moderation/models && cp ./tmp/moderation/kor_unsmile_int8_v2/* moderation/models/
az acr build -r acrmeoningreosin -t storywalk-moderation:v2 moderation/
```

## 데이터

- 모델 파일(`*.onnx`, `tokenizer.json`, `model_meta.json`)은 Blob `models/moderation/kor_unsmile_int8_<버전>/`에 두고 Git에 올리지 않습니다.
- 학습 데이터와 평가 닉네임은 욕설이 들어 있어 레포에 올리지 않습니다. 테스트에도 실제 욕설을 넣지 않습니다.
- 로그에는 차단된 칸과 혐오 종류만 남기고 입력 원문은 남기지 않습니다.

## Model Contract

| 항목 | 내용 |
| --- | --- |
| 입력 | `POST /moderate` `{"text": str, "field": str \| null}` |
| 출력 | `{"blocked": bool, "labels": list[str], "score": float \| null, "model_version": str}` |
| 모델 버전 | `kor_unsmile_int8_v2` (`smilegate-ai/kor_unsmile@f597423` + 닉네임 파인튜닝) |
| 기준값 | `thresholds/kor_unsmile_int8_v2.json`. 혐오 종류 9개 중 하나라도 기준값 이상이면 `blocked = true` |
| 적용 칸 | `field`가 `MODEL_FIELDS`(기본 `nickname`)에 있거나 없을 때만 모델을 씁니다. 그 밖의 칸은 `blocked = false` |
| 모델을 못 읽을 때 | `/moderate`와 `/health`가 503. 백엔드는 금칙어 목록만으로 판정 |

| 필드 | 설명 |
| --- | --- |
| `labels` | 기준값을 넘은 혐오 종류. 로그용이며 사용자에게 보여주지 않습니다 |
| `score` | 가장 높은 점수를 0~1로 바꾼 참고값. 모델을 쓰지 않은 칸은 `null` |
| `model_version` | `model_meta.json`의 `version`. 배포 후 `GET /health`로 확인합니다 |

모델 버전을 바꿀 때는 이 표와 `thresholds/`를 같이 수정합니다.

## 출처·라이선스

| 자료 | 라이선스 |
| --- | --- |
| `smilegate-ai/kor_unsmile` 모델 (Smilegate AI) | Apache 2.0 |
| UnSmile 데이터 (Smilegate AI) | CC BY-NC-ND 4.0 (비상업) |
| [KOLD](https://github.com/boychaboy/KOLD) (파인튜닝 데이터) | 명시된 라이선스 없음. 저장소 안내대로 걸러내기 용도로만 씀 |
| KcBERT (`beomi/kcbert-base`, 바탕 모델) | 모델 카드 참고 |

파인튜닝 모델은 비상업 데이터로 학습해 이 프로젝트 안에서만 쓰고 공개 배포하지 않습니다.
