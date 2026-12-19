# 건물 인식

참조 사진을 Azure AI Vision으로 벡터로 바꿔 DB(`place_image_embeddings`)에 저장합니다. 백엔드는 사용자가 찍은 사진을 이 벡터와 비교합니다.

## 실행 전 준비

- 사진을 Blob `curated` 컨테이너의 `{place_id}/` 아래에 올립니다.
- `place_images`에 등록합니다. (`is_reference = true`, `blob_path = {place_id}/{파일 이름}`)
- `az login` 계정에 `Storage Blob Data Reader` 역할이 필요합니다.

## 실행

```bash
az login
python recognition/build_index.py --dry-run  # 대상 확인
python recognition/build_index.py
```

사진을 추가하거나 모델 버전을 바꾸면 다시 실행합니다. 이미 처리한 사진은 건너뜁니다.

## 모델 기준

| 항목 | 값 |
| --- | --- |
| 모델 버전 | `2023-04-15` (`VISION_MODEL_VERSION`) |
| 인식 성공 | `confidence >= 0.85` |
| 입력 | 사진 (필수), `lat`/`lng` (선택) |
| 출력 | `place_id`, `confidence` |

`confidence`는 확률이 아니라 유사도라서 화면에 `%`로 표시하지 않습니다.

값을 바꿀 때는 백엔드 `app/recognitions/config.py`도 같이 수정합니다.

## 참고

- 인식 테스트용 사진은 참조 사진과 따로 둡니다.
- 썸네일 URL은 `places.thumbnail_path`에 저장합니다. 비어 있으면 백엔드는 등록된 표시용 사진 중 첫 번째를 사용합니다.
