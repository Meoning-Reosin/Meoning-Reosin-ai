"""서버 API 테스트. 모델 파일 없이 가짜 판정기로 돈다."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

import app as server  # noqa: E402
from moderation import ModerationResult  # noqa: E402


class FakeModerator:
    version = "fake_v1"

    def judge(self, text):
        blocked = text == "막힐닉네임"
        scores = {"지역": 3.0 if blocked else -4.0, "종교": -5.0}
        return ModerationResult(blocked=blocked, labels=["지역"] if blocked else [], scores=scores,
                                model_version=self.version)


def client(moderator):
    c = TestClient(server.app)
    c.__enter__()  # lifespan 실행 (MODEL_DIR이 없으니 None으로 로드됨)
    server.state["moderator"] = moderator
    return c


def test_contract_matches_backend_remote_moderator():
    r = client(FakeModerator()).post("/moderate", json={"text": "막힐닉네임"})
    assert r.status_code == 200
    data = r.json()
    assert set(data) == {"blocked", "labels", "score", "model_version"}
    assert data["blocked"] is True and data["labels"] == ["지역"]
    assert 0 <= data["score"] <= 1 and data["model_version"] == "fake_v1"


def test_pass():
    data = client(FakeModerator()).post("/moderate", json={"text": "서울산책"}).json()
    assert data["blocked"] is False and data["labels"] == []


def test_non_nickname_field_skips_model():
    data = client(FakeModerator()).post("/moderate", json={"text": "막힐닉네임", "field": "content"}).json()
    assert data["blocked"] is False and data["score"] is None


def test_nickname_field_uses_model():
    data = client(FakeModerator()).post("/moderate", json={"text": "막힐닉네임", "field": "nickname"}).json()
    assert data["blocked"] is True


def test_503_when_model_missing():
    c = client(None)
    assert c.get("/health").status_code == 503
    assert c.post("/moderate", json={"text": "서울산책"}).status_code == 503


def test_health_ok():
    r = client(FakeModerator()).get("/health")
    assert r.status_code == 200 and r.json()["model_version"] == "fake_v1"
