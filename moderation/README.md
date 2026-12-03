# 닉네임 판정

닉네임에 특정 집단을 비하하는 표현이 있는지 판정합니다. 공개 모델 [`smilegate-ai/kor_unsmile`](https://huggingface.co/smilegate-ai/kor_unsmile)을 ONNX INT8로 줄여 판정 서버로 띄우고, 백엔드(`app/moderation/client.py`의 `RemoteModerator`)가 이 서버를 부릅니다.

> 이 폴더는 AI 레포의 예외입니다. 다른 폴더는 미리 데이터를 만드는 코드만 두지만, `app.py`·`moderation.py`·`Dockerfile`은 서비스 중에 ACA에서 실행되는 판정 서버입니다.

| 파일 | 하는 일 |
| --- | --- |
| `app.py` | 판정 서버 (`POST /moderate`, `GET /health`) |
| `moderation.py` | 판정 로직: 토크나이저 → ONNX 모델 → 혐오 종류별 기준값 비교 |
| `Dockerfile`, `requirements.txt` | 판정 서버 이미지 |
| `export_onnx.py`, `requirements-export.txt` | 원본 모델 → ONNX INT8 + `tokenizer.json` + `model_meta.json` |
| `thresholds/` | 모델 버전별 기준값 9개 |
| `tests/` | 가짜 모델로 도는 테스트 (모델 파일 없이 실행) |

## 실행

### 모델 파일 만들기 (모델이 바뀔 때만)

```bash
python -m pip install -r moderation/requirements-export.txt
python moderation/export_onnx.py --version v1 \
  --thresholds moderation/thresholds/kor_unsmile_int8_v1.json --out moderation/models
```

원본 모델은 고정 커밋으로 내려받습니다. 같은 버전으로 다시 만들면 `model_meta.json`의 `model_sha256`과 같은 파일이 나옵니다.
파인튜닝 모델은 `--model-dir`로 폴더를 지정하고 새 버전 이름(`v2` 등)과 새 기준값 파일을 씁니다.

### 판정 서버 로컬 실행

```bash
python -m pip install -r moderation/requirements.txt
cd moderation
MODEL_DIR=models uvicorn app:app --port 8100
curl -X POST localhost:8100/moderate -H 'Content-Type: application/json' -d '{"text": "서울산책"}'
```

백엔드 `.env`에 `MODERATION_URL=http://127.0.0.1:8100/moderate`를 넣으면 로컬 백엔드가 이 서버를 씁니다.

### 테스트

```bash
python -m pip install -r moderation/requirements.txt -r moderation/requirements-dev.txt
cd moderation && python -m pytest tests
```

### 배포

1. `export_onnx.py`가 만든 파일 3개를 Blob `models` 컨테이너의 `moderation/kor_unsmile_int8_<버전>/`에 올립니다.
2. 빌드할 때 그 파일 3개를 `moderation/models/`로 받은 뒤 `moderation/`에서 이미지를 빌드합니다.

```bash
az storage blob download-batch --account-name stmeoningreosindev --auth-mode login \
  -s models --pattern "moderation/kor_unsmile_int8_v1/*" -d ./tmp
mkdir -p moderation/models && cp ./tmp/moderation/kor_unsmile_int8_v1/* moderation/models/
az acr build -r acrmeoningreosin -t storywalk-moderation:v1 moderation/
```

3. ACA 판정 앱(내부 ingress, 포트 8100, 0.75 vCPU / 1.5 GiB)에 배포하고, 백엔드 앱의 `MODERATION_URL`을 판정 앱 주소로 설정합니다.

모델을 바꿀 때는 1~2를 새 버전으로 하고 판정 앱만 다시 배포합니다. 백엔드는 다시 배포하지 않습니다.

## 데이터

- 모델 파일(`*.onnx`, `tokenizer.json`, `model_meta.json`)은 Git에 올리지 않고 Blob `models/moderation/<버전>/`에 둡니다. `moderation/models/`는 `.gitignore`에 있습니다.
- 기준값을 정할 때 쓴 평가 닉네임과 결과는 욕설이 들어 있어 레포에 올리지 않습니다. 결과 숫자는 아래에 적습니다.
- 테스트에도 실제 욕설 문자열을 넣지 않습니다.

## Model Contract

| 항목 | 내용 |
| --- | --- |
| 입력 | `POST /moderate` `{"text": str, "field": str \| null}` |
| 출력 | `{"blocked": bool, "labels": list[str], "score": float \| null, "model_version": str}` |
| 모델 버전 | `kor_unsmile_int8_v1` (`smilegate-ai/kor_unsmile@f597423`) |
| 기준값 | 혐오 종류 9개마다 다름(아래 표). 하나라도 기준값 이상이면 `blocked = true` |
| 적용 칸 | `field`가 `nickname`이거나 없을 때만 모델을 씁니다. `title`·`memo`·`content`는 `blocked = false` (기준값을 닉네임으로 정했기 때문) |
| 모델을 못 읽을 때 | `/moderate`와 `/health`가 503. 백엔드는 금칙어 목록만으로 판정 |
| 백엔드 호출 위치 | `app/moderation/client.py` (`RemoteModerator`, 타임아웃 2초) |

출력 필드

| 필드 | 설명 |
| --- | --- |
| `blocked` | 차단 여부 |
| `labels` | 기준값을 넘은 혐오 종류 (예: `["지역"]`). 로그용이며 사용자에게 보여주지 않습니다 |
| `score` | 9개 종류 중 가장 높은 점수를 0~1로 바꾼 값. 참고용이며 판정은 종류별 기준값으로 합니다 |
| `model_version` | `model_meta.json`의 `version` |

기준값 (`thresholds/kor_unsmile_int8_v1.json`, sigmoid 이전 로짓)

| 여성/가족 | 남성 | 성소수자 | 인종/국적 | 연령 | 지역 | 종교 | 기타 혐오 | 악플/욕설 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.856 | 1.272 | 2.187 | 2.184 | −0.519 | 2.431 | 3.006 | 1.126 | 2.396 |

기준값은 평가용 닉네임 167개 중 정상 닉네임 89개를 하나도 막지 않는 범위에서 가장 많이 잡는 값으로 정했습니다. 원본이 아닌 INT8 모델 점수로 정했습니다.

## 성능

| 평가 | 정상인데 막음 | 막아야 할 것 중 잡음 |
| --- | ---: | ---: |
| 평가용 닉네임 60개 (기준값을 정할 때 안 본 것) | 2 / 35 | 7 / 25 (집단 비하 7/10, 욕설 0/15) |
| [APEACH](https://huggingface.co/datasets/jason9693/APEACH) 3,770 | 3.8% | 33.4% |
| [Curse-detection](https://github.com/2runo/Curse-detection-data) 5,804 | 1.4% | 17.5% |
| KOLD 집단 겨냥 댓글 160 | 0% | 13.8% |

- 집단 비하는 잡지만 단순 욕설은 거의 못 잡습니다. 욕설은 백엔드 금칙어 목록이 맡습니다.
- 지역·성별 이름이 들어간 정상 닉네임을 막을 때가 있습니다.
- 판정 1회 약 10ms, 메모리 평소 약 550MB (CPU 1 스레드 기준).

## 출처·라이선스

| 자료 | 라이선스 |
| --- | --- |
| `smilegate-ai/kor_unsmile` 모델 (Smilegate AI) | Apache 2.0 |
| UnSmile 데이터 (모델 학습 데이터, Smilegate AI) | CC BY-NC-ND 4.0 (비상업) |
| KcBERT (`beomi/kcbert-base`, 바탕 모델) | 모델 카드 참고 |
