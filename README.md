# Meoning-Reosin-ai

워크크 프로젝트의 AI 레포입니다. 건물 인식용 참조 벡터, 장소 추천용 태그, 연결 설명(RAG)용 근거 문단을 만들고, 닉네임 판정 서버를 둡니다.

## AI 기능

| 기능 | Azure 서비스 | 실행 안내 | 저장 테이블 | 백엔드 코드 |
| --- | --- | --- | --- | --- |
| 건물 인식 | Azure AI Vision (이미지 임베딩) | [recognition](recognition/README.md) | `place_image_embeddings` | `app/recognitions/client.py` |
| 추천 태그 | Azure OpenAI (채팅·텍스트 임베딩) | [recommend](recommend/README.md) | `place_axis_tags` | `app/recommendations/axis_vectors.py` |
| 연결 설명 (RAG) | Azure OpenAI (텍스트 임베딩·채팅) | [description](description/README.md) | `place_paragraph` | `app/recommendations/explainer.py` |
| 닉네임 판정 | Azure Container Apps (공개 모델 kor_unsmile, ONNX INT8) | [moderation](moderation/README.md) | - (모델 파일은 Blob `models`) | `app/moderation/client.py` |

혼잡도 예측은 예정 기능입니다.

## 폴더 구조

```text
Meoning-Reosin-ai/
├── .env.example        # 환경 변수 설정 예시
├── requirements.txt
├── README.md
├── recognition/        # 건물 인식용 참조 벡터
├── recommend/          # 추천 태그 추출·검수·적재
├── description/        # 연결 설명용 근거 문단 적재
└── moderation/         # 닉네임 판정 서버 (예외: 서비스 중 ACA에서 실행되는 코드)
```

## 로컬 환경 설정

레포 루트에서 Python 3.12 환경을 준비합니다. `venv`를 사용하는 경우 다음 명령을 실행합니다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

Windows PowerShell에서는 `.\.venv\Scripts\Activate.ps1`로 가상환경을 활성화합니다. conda를 사용하는 경우 다음 명령을 실행합니다.

```bash
conda create -n wcc-ai python=3.12
conda activate wcc-ai
```

환경을 활성화한 뒤 의존성을 설치합니다. 처음 설정할 때 `.env.example`을 `.env`로 복사하고, 실행할 기능에 필요한 접속 정보와 설정값을 채웁니다.

```bash
python -m pip install -r requirements.txt
cp .env.example .env
```

`.env`는 커밋하지 않습니다. 공유할 환경 변수 이름과 예시는 `.env.example`에 추가합니다.

## 데이터 준비 및 적재

건물 인식과 추천 태그에는 백엔드 Alembic 마이그레이션 `0001`이 필요하며, 연결 설명에는 `0002`까지 필요합니다. 처음 실행할 때는 각 스크립트에 `--dry-run`을 붙여 대상을 확인합니다. `VISION_MODEL_VERSION`과 `EMBED_MODEL_VERSION`은 각각 대응하는 백엔드 설정과 맞춥니다.

### 건물 인식

참조 사진을 Azure Blob Storage의 `curated` 컨테이너에 올리고 `place_images`에 수동 등록합니다. 등록 행의 `is_reference`는 `true`, `blob_path`는 `{place_id}/{파일 이름}`으로 설정합니다.

```bash
az login
python recognition/build_index.py --dry-run
python recognition/build_index.py
```

인식 검증용 사진은 참조 사진과 분리해 두고, 테스트할 때 인식 API에 파일로 보냅니다. 썸네일 URL은 `places.thumbnail_path`에 저장합니다. 이 값이 비어 있으면 백엔드는 등록된 표시용 사진 중 첫 번째 사진을 사용합니다.

### 추천 태그

`places`에 장소가 등록돼 있고 `place_scripts`에 같은 `place_id`의 한국어 대본(`language = 'ko'`)이 있어야 합니다. `0001`이 `axes`에 시대(`era`), 건물(`building`), 종교(`religion`)의 기본 설명을 넣습니다.

1. `python recommend/extract_tags.py`로 로컬 `recommend/tags.csv`에 태그와 근거 초안을 만듭니다.
2. CSV에서 태그와 근거를 검수하고 완료한 행을 `reviewed=true`로 표시합니다.
3. 전체 검수본으로 `python recommend/embed_tags.py`를 실행합니다. 같은 모델 버전의 `place_axis_tags` 데이터가 검수본 기준으로 교체됩니다.

### 연결 설명 (RAG)

한국어 대본이 준비되면 `description/load_paragraphs.py`로 근거 문단을 만들어 `place_paragraph`에 저장합니다. 이 작업은 추천 태그 검수와 병행할 수 있습니다.

```bash
python description/load_paragraphs.py --dry-run
python description/load_paragraphs.py
```

## 데이터 규칙

- 원본과 참조 사진은 Azure Blob Storage에 보관합니다.
- 검수한 `recommend/tags.csv`는 수정 이력을 남길 수 있도록 레포에서 관리합니다.
