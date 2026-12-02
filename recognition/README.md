# 건물 인식

참조 사진을 Azure AI Vision으로 임베딩해 DB(`place_image_embeddings`)에 저장합니다. 백엔드(`app/recognitions/client.py`)는 사용자가 찍은 사진을 이 벡터와 비교합니다.

| 파일 | 하는 일 |
| --- | --- |
| `build_index.py` | 참조 사진 → 벡터 → DB `place_image_embeddings` |

## 실행

참조 사진이 추가되거나 모델 버전이 바뀌면 실행합니다. 먼저 Blob에 사진이 있고 `place_images`에 참조 사진으로 등록되어 있는지 확인합니다.

```bash
az login
python recognition/build_index.py --dry-run  # 임베딩할 사진 목록 확인
python recognition/build_index.py
```

`build_index.py`는 현재 모델 버전의 임베딩이 없는 참조 사진을 처리합니다.

## 데이터

- 정제된 참조 사진은 Blob `curated` 컨테이너의 `{place_id}/` 경로에 장소별로 저장합니다.
- `place_images`의 참조 사진 행은 수동으로 관리합니다. `is_reference`는 `true`로 설정하고 `blob_path`는 컨테이너 기준 경로인 `{place_id}/{파일 이름}`으로 저장합니다.
- 임베딩 실행에 쓰는 DB 계정은 `place_images` 읽기와 `place_image_embeddings` 읽기·삽입 권한이 필요합니다.

## Model Contract

| 항목 | 내용 |
| --- | --- |
| 입력 | 사진 (필수), `lat`/`lng` (선택) |
| 출력 | `Prediction` |
| 모델 버전 | Azure AI Vision `2023-04-15` (`VISION_MODEL_VERSION`) |
| 기준값 | `confidence >= 0.85`일 때 인식 성공 |
| 백엔드 호출 위치 | `app/recognitions/client.py` |

`Prediction` 필드

| 필드 | 타입 | 설명 |
| --- | --- | --- |
| `place_id` | int | 인식된 장소 ID |
| `confidence` | float | 사진 임베딩과 장소 임베딩의 유사도 |

> `confidence`는 확률이 아니라 유사도입니다. 화면에 `%`로 표시하지 않습니다.

모델 버전을 바꿀 때는 이 표와 백엔드 `app/recognitions/client.py`를 같이 수정합니다.
기준값은 백엔드 `app/recognitions/config.py`의 `RECOGNITION_CONFIDENCE_THRESHOLD`와 같은 값으로 맞춥니다.
