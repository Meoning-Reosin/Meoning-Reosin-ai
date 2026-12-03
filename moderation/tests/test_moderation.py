"""판정 모듈 테스트. 모델 파일 없이 가짜 모델로 돈다 (CI용).

실행 (server 폴더에서): python -m pytest tests
"""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from moderation import NicknameModerator  # noqa: E402

META = {
    "version": "test",
    "labels": ["여성/가족", "남성", "성소수자", "인종/국적", "연령", "지역", "종교", "기타 혐오", "악플/욕설"],
    "thresholds": {"여성/가족": 0.9, "남성": 1.3, "성소수자": 2.2, "인종/국적": 2.2, "연령": -0.5,
                   "지역": 2.4, "종교": 3.0, "기타 혐오": 1.1, "악플/욕설": 2.4},
}


class FakeEncoding:
    def __init__(self, n):
        self.ids = list(range(n))
        self.attention_mask = [1] * n
        self.type_ids = [0] * n


class FakeTokenizer:
    def __init__(self):
        self.seen = []

    def encode(self, text):
        self.seen.append(text)
        return FakeEncoding(len(text) + 2)


class FakeSession:
    """닉네임별로 정해 둔 로짓(10칸)을 돌려준다."""

    def __init__(self, table):
        self.table = table
        self.tokenizer = None

    def run(self, names, feed):
        assert names == ["logits"]
        assert set(feed) == {"input_ids", "attention_mask", "token_type_ids"}
        assert feed["input_ids"].dtype == np.int64 and feed["input_ids"].shape[0] == 1
        return [np.array([self.table[self.tokenizer.seen[-1]]], dtype=np.float32)]


def make(table):
    tokenizer, session = FakeTokenizer(), FakeSession(table)
    session.tokenizer = tokenizer
    return NicknameModerator(session, tokenizer, META)


LOW = [-5.0] * 9 + [3.0]


def test_pass_when_all_below_threshold():
    result = make({"서울산책": LOW}).judge("서울산책")
    assert not result.blocked and result.labels == []


def test_block_when_one_label_reaches_threshold():
    logits = LOW.copy()
    logits[6] = 3.0  # 종교 기준값과 같음 → 차단 (기준값 이상이면 차단)
    result = make({"테스트닉": logits}).judge("테스트닉")
    assert result.blocked and result.labels == ["종교"]


def test_each_label_uses_its_own_threshold():
    logits = LOW.copy()
    logits[6] = 2.9  # 종교 3.0 미만 → 통과
    logits[5] = 2.39  # 지역 2.4 미만 → 통과
    assert not make({"테스트닉": logits}).judge("테스트닉").blocked


def test_clean_column_is_ignored():
    logits = [-5.0] * 9 + [99.0]
    assert not make({"테스트닉": logits}).judge("테스트닉").blocked


def test_input_is_nfc_normalized():
    nfd = "서울"  # '서울'을 자모로 분해한 NFD 문자열
    moderator = make({"서울": LOW})
    moderator.judge(nfd)
    assert moderator._tokenizer.seen[-1] == "서울"


def test_load_or_none_returns_none_without_files(tmp_path=None):
    folder = Path(tmp_path or "/nonexistent-moderation-folder")
    assert NicknameModerator.load_or_none(folder) is None


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
