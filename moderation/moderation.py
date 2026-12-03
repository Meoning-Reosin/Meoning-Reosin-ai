"""닉네임 혐오 표현 판정 로직. 판정 서버(app.py)가 시작할 때 1회 불러 쓴다.

필요한 패키지: onnxruntime, tokenizers (numpy는 onnxruntime과 함께 설치됨)
필요한 파일(한 폴더): model_meta.json, tokenizer.json, model_meta.json의 model_file

사용 예:
    moderator = NicknameModerator.load(Path("models"))
    result = moderator.judge("서울산책")   # ModerationResult(blocked=False, ...)

모델 파일을 못 읽으면 load_or_none()이 None을 돌려준다. 이때 판정 서버는 503을 주고,
백엔드는 금칙어 목록만으로 판정한다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModerationResult:
    blocked: bool
    labels: list[str] = field(default_factory=list)   # 기준값을 넘은 혐오 종류 (로그용, 사용자에게 보여주지 않음)
    scores: dict[str, float] = field(default_factory=dict)
    model_version: str = ""


class NicknameModerator:
    def __init__(self, session, tokenizer, meta: dict):
        self._session = session
        self._tokenizer = tokenizer
        self._labels: list[str] = meta["labels"]
        self._thresholds = np.array([meta["thresholds"][name] for name in self._labels], dtype=np.float32)
        self.version: str = meta["version"]

    @classmethod
    def load(cls, folder: Path, verify_hash: bool = True) -> "NicknameModerator":
        import onnxruntime as ort
        from tokenizers import Tokenizer

        meta = json.loads((folder / "model_meta.json").read_text(encoding="utf-8"))
        model_path = folder / meta["model_file"]
        tokenizer_path = folder / meta["tokenizer_file"]
        if verify_hash:
            for path, expected in ((model_path, meta["model_sha256"]), (tokenizer_path, meta["tokenizer_sha256"])):
                if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
                    raise ValueError(f"파일 해시가 model_meta.json과 다름: {path.name}")

        tokenizer = Tokenizer.from_file(str(tokenizer_path))
        tokenizer.enable_truncation(max_length=meta["max_length"])
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(str(model_path), sess_options=options, providers=["CPUExecutionProvider"])
        return cls(session, tokenizer, meta)

    @classmethod
    def load_or_none(cls, folder: Path) -> "NicknameModerator | None":
        try:
            moderator = cls.load(folder)
        except Exception:  # 모델이 없거나 깨져도 서버는 떠야 한다
            logger.warning("닉네임 판정 모델을 불러오지 못해 판정 없이 동작합니다", exc_info=True)
            return None
        logger.info("닉네임 판정 모델 로드: %s", moderator.version)
        return moderator

    def judge(self, nickname: str) -> ModerationResult:
        text = unicodedata.normalize("NFC", nickname)
        enc = self._tokenizer.encode(text)
        feed = {
            "input_ids": np.array([enc.ids], dtype=np.int64),
            "attention_mask": np.array([enc.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([enc.type_ids], dtype=np.int64),
        }
        logits = self._session.run(["logits"], feed)[0][0][: len(self._labels)]
        matched = [name for name, score, limit in zip(self._labels, logits, self._thresholds) if score >= limit]
        return ModerationResult(
            blocked=bool(matched),
            labels=matched,
            scores={name: round(float(score), 4) for name, score in zip(self._labels, logits)},
            model_version=self.version,
        )
