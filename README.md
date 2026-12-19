# Meoning-Reosin-ai

워크크 프로젝트의 AI 레포입니다. 건물 인식용 참조 벡터, 장소 추천용 태그, 연결 설명(RAG)용 근거 문단을 만들고, 혐오 표현 판정 서버를 둡니다.

## AI 기능

| 기능 | Azure 서비스 | 실행 안내 | 저장 테이블 | 백엔드 코드 |
| --- | --- | --- | --- | --- |
| 건물 인식 | Azure AI Vision (이미지 임베딩) | [recognition](recognition/README.md) | `place_image_embeddings` | `app/recognitions/client.py` |
| 추천 태그 | Azure OpenAI (채팅·텍스트 임베딩) | [recommend](recommend/README.md) | `place_axis_tags` | `app/recommendations/axis_vectors.py` |
| 연결 설명 (RAG) | Azure OpenAI (텍스트 임베딩·채팅) | [description](description/README.md) | `place_paragraph` | `app/recommendations/explainer.py` |
| 혐오 표현 판정 (닉네임·챗봇) | Azure Container Apps (공개 모델 kor_unsmile, ONNX INT8) | [moderation](moderation/README.md) | - (모델 파일은 Blob `models`) | `app/moderation/client.py` |

## 폴더 구조

```text
Meoning-Reosin-ai/
├── .env.example        # 환경 변수 설정 예시
├── requirements.txt
├── README.md
├── recognition/        # 건물 인식용 참조 벡터
├── recommend/          # 추천 태그 추출·검수·적재
├── description/        # 연결 설명용 근거 문단 적재
└── moderation/         # 혐오 표현 판정 서버 (예외: 서비스 중 ACA에서 실행되는 코드)
```

## 로컬 환경 설정

레포 루트에서 Python 3.12 환경을 준비합니다. `venv`를 사용하는 경우 다음 명령을 실행합니다.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
```

Windows PowerShell에서는 다음 명령으로 가상환경을 활성화합니다.

```powershell
.\.venv\Scripts\Activate.ps1
```

conda를 사용하는 경우 다음 명령을 실행합니다.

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

백엔드 Alembic 마이그레이션이 필요합니다(건물 인식 `0001`, 연결 설명 `0002`, 추천 태그 `0007`까지). 처음에는 `--dry-run`으로 대상을 확인하고, `VISION_MODEL_VERSION`과 `EMBED_MODEL_VERSION`은 백엔드 설정과 맞춥니다.

### 1. 건물 인식

참조 사진을 임베딩해 `place_image_embeddings`에 저장합니다. → [recognition/README.md](recognition/README.md)

### 2. 추천 태그

장소 해설에서 태그를 뽑아 `place_axis_tags`에 저장합니다. → [recommend/README.md](recommend/README.md)

(태그 추출 → 검수 → 영어 번역 → 검수 → DB 적재)

### 3. 연결 설명 (RAG)

장소 해설을 근거 문단으로 나눠 `place_paragraph`에 저장합니다. → [description/README.md](description/README.md)

## 서비스 실행 시 돌아가는 기능

### 4. 혐오 표현 판정 서버

의존성을 따로 설치합니다. 실행·테스트·배포 → [moderation/README.md](moderation/README.md)

## 데이터 규칙

- 원본과 참조 사진은 Azure Blob Storage에 보관합니다.
- 검수한 `recommend/tags.csv`는 레포에 올리지 않고 따로 보관합니다.
