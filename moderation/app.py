"""닉네임 혐오 표현 판정 서버 (ACA 내부 앱).

백엔드 app/moderation/client.py의 RemoteModerator가 부르는 약속을 따른다.
    POST /moderate  {"text": "...", "field": "nickname"(선택)}
      → 200 {"blocked": bool, "labels": [...], "score": 0~1 | null, "model_version": "..."}
    GET  /health    → 200 (모델 로드됨) / 503 (모델 없음)

- 기준값은 닉네임으로 정한다. field가 오고 MODEL_FIELDS(기본 "nickname")에 없으면 모델을 쓰지 않고 통과시킨다.
  field가 없으면 닉네임처럼 판정한다.
- 모델을 못 불러오면 /moderate가 503을 준다. 백엔드는 이때 금칙어 목록만으로 판정한다(가입이 막히지 않음).

환경변수: MODEL_DIR (기본 /app/models), MODEL_FIELDS (쉼표 구분, 기본 nickname)
실행: uvicorn app:app --host 0.0.0.0 --port 8100
"""

import logging
import math
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from moderation import NicknameModerator

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("moderation")
MODEL_DIR = Path(os.environ.get("MODEL_DIR", "/app/models"))
MODEL_FIELDS = {f.strip() for f in os.environ.get("MODEL_FIELDS", "nickname").split(",") if f.strip()}

state: dict = {"moderator": None}


@asynccontextmanager
async def lifespan(app: FastAPI):
    state["moderator"] = NicknameModerator.load_or_none(MODEL_DIR)
    yield


app = FastAPI(title="닉네임 판정", lifespan=lifespan)


class ModerateRequest(BaseModel):
    text: str = Field(max_length=2000)
    field: str | None = None


class ModerateResponse(BaseModel):
    blocked: bool
    labels: list[str]
    score: float | None
    model_version: str


@app.get("/health")
def health():
    moderator = state["moderator"]
    if moderator is None:
        raise HTTPException(status_code=503, detail="model not loaded")
    return {"status": "ok", "model_version": moderator.version}


@app.post("/moderate", response_model=ModerateResponse)
def moderate(body: ModerateRequest) -> ModerateResponse:
    moderator = state["moderator"]
    if moderator is None:
        raise HTTPException(status_code=503, detail="model not loaded")
    if body.field is not None and body.field not in MODEL_FIELDS:
        return ModerateResponse(blocked=False, labels=[], score=None, model_version=moderator.version)
    result = moderator.judge(body.text)
    top = max(result.scores.values())
    score = 1 / (1 + math.exp(-top))  # 9개 혐오 종류 중 가장 높은 점수를 0~1로 (로그·참고용)
    if result.blocked:
        logger.info("blocked field=%s labels=%s", body.field, result.labels)  # 원문은 남기지 않는다
    return ModerateResponse(blocked=result.blocked, labels=result.labels, score=round(score, 4),
                            model_version=result.model_version)
