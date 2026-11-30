# Meoning-Reosin-ai

워크크 프로젝트의 AI 레포입니다. 건물 인식, 추천, RAG 설명, 혼잡도 예측 코드를 둡니다.


## AI 기능

| 기능 | Azure 서비스 | 코드 위치 (AI 레포) | 코드 위치 (백엔드) | 상태 |
| --- | --- | --- | --- | --- |
| 건물 인식 | Azure AI Vision (멀티모달 임베딩) | [`recognition/`](recognition/README.md) | `app/recognitions/client.py` | 진행 중 |
| 추천 | Azure OpenAI (chat, 텍스트 임베딩) | [`recommend/`](recommend/README.md) | <!-- TODO --> | 진행 중 |
| RAG 설명 | <!-- TODO: Azure OpenAI, AI Search 등 --> | `description/` | <!-- TODO --> | 예정 |
| 혼잡도 ML | <!-- TODO: Azure Machine Learning 등 --> | `congestion/` | <!-- TODO --> | 예정 |

기능별 실행 방법과 세부 규칙은 각 폴더의 `README.md`에 있습니다.

## 폴더 구조

```
Meoning-Reosin-ai/
├── .env.example        # 환경 변수 이름 (값 없음)
├── requirements.txt
├── README.md
├── recognition/        # 건물 인식
└── recommend/          # 추천
```

- `recognition/`, `recommend/`, `description/`, `congestion/`은 각 기능 브랜치에서 만듭니다.
- `common/`은 같은 코드가 두 곳에서 필요해질 때 만듭니다.


## 실행 방법

Python 3.12

```bash
python3.12 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # .env에 실제 값을 채웁니다
```

conda를 쓴다면 앞의 두 줄 대신 아래를 실행합니다.

```bash
conda create -n wcc-ai python=3.12
conda activate wcc-ai
```

`.env`는 커밋하지 않습니다. 새 변수가 생기면 `.env.example`에 이름만 추가합니다.

## 데이터 규칙

- 사진과 데이터는 레포에 올리지 않고 Azure Blob Storage에 둡니다.
- 예외: 사람이 검수하는 추천 태그 파일(`recommend/tags.csv`)은 레포에 올립니다. 고친 기록을 git에 남기기 위해서입니다.
