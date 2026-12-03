"""kor_unsmile 원본을 ONNX INT8로 줄이고, 판정 서버가 읽는 파일 3개를 만든다.

만드는 파일 (--out 폴더):
  kor_unsmile_int8_<버전>.onnx   모델 본체 (약 180MB)
  tokenizer.json                 글자 → 숫자 사전 (원본에서 복사)
  model_meta.json                버전, 파일 해시, 혐오 종류별 기준값 9개

설치: python -m pip install -r moderation/requirements-export.txt
실행: python moderation/export_onnx.py --version v1 --thresholds moderation/thresholds/kor_unsmile_int8_v1.json --out moderation/models
만든 파일 3개를 Blob models/moderation/kor_unsmile_int8_<버전>/에 올린다.
"""

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

import onnx
import torch
from huggingface_hub import snapshot_download
from onnxruntime.quantization import QuantType, quantize_dynamic
from onnxruntime.quantization.shape_inference import quant_pre_process
from transformers import AutoModelForSequenceClassification, AutoTokenizer

MODEL_ID = "smilegate-ai/kor_unsmile"
REVISION = "f597423eeff8e6da99cad85cbe3a81adf5225637"  # 원본 고정 커밋
FILES = ("config.json", "pytorch_model.bin", "tokenizer.json", "tokenizer_config.json",
         "special_tokens_map.json", "vocab.txt")
LABELS = ["여성/가족", "남성", "성소수자", "인종/국적", "연령", "지역", "종교", "기타 혐오", "악플/욕설"]
INPUTS = ("input_ids", "attention_mask", "token_type_ids")


class LogitsOnly(torch.nn.Module):
    def __init__(self, model):
        super().__init__()
        self.model = model

    def forward(self, input_ids, attention_mask, token_type_ids):
        return self.model(input_ids=input_ids, attention_mask=attention_mask, token_type_ids=token_type_ids).logits


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", required=True, help="예: v1")
    parser.add_argument("--thresholds", required=True, type=Path, help="혐오 종류 9개 기준값 JSON")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--model-dir", type=Path, help="원본 대신 쓸 모델 폴더 (파인튜닝 모델)")
    args = parser.parse_args()

    thresholds = json.loads(args.thresholds.read_text(encoding="utf-8"))
    if list(thresholds) != LABELS:
        raise ValueError(f"기준값 JSON의 키 순서가 달라요: {LABELS}")

    source = args.model_dir or Path(snapshot_download(MODEL_ID, revision=REVISION, allow_patterns=FILES))
    tokenizer = AutoTokenizer.from_pretrained(source)
    model = AutoModelForSequenceClassification.from_pretrained(
        source, attn_implementation="eager", use_safetensors=False).eval()
    if [model.config.id2label[i] for i in range(9)] != LABELS:
        raise ValueError(f"모델 라벨 순서가 달라요: {model.config.id2label}")

    name = f"kor_unsmile_int8_{args.version}"
    args.out.mkdir(parents=True, exist_ok=True)
    sample = tokenizer("서울산책", return_tensors="pt")
    with TemporaryDirectory() as tmp:
        fp32, prepared, int8 = Path(tmp) / "fp32.onnx", Path(tmp) / "prepared.onnx", Path(tmp) / "int8.onnx"
        with torch.no_grad():
            torch.onnx.export(
                LogitsOnly(model), tuple(sample[k] for k in INPUTS), fp32,
                input_names=list(INPUTS), output_names=["logits"],
                dynamic_axes={**{k: {0: "batch", 1: "sequence"} for k in INPUTS}, "logits": {0: "batch"}},
                opset_version=17, dynamo=False,
            )
        quant_pre_process(fp32, prepared, skip_optimization=True, skip_symbolic_shape=True)
        quantize_dynamic(prepared, int8, op_types_to_quantize=["MatMul"], weight_type=QuantType.QInt8,
                         extra_options={"MatMulConstBOnly": True})
        ops = Counter(node.op_type for node in onnx.load(int8).graph.node)
        if not ops["MatMulInteger"]:
            raise RuntimeError("INT8 변환이 되지 않았어요")
        shutil.move(int8, args.out / f"{name}.onnx")
    shutil.copy(Path(source) / "tokenizer.json", args.out / "tokenizer.json")

    meta = {
        "version": name,
        "model_file": f"{name}.onnx",
        "model_sha256": sha256(args.out / f"{name}.onnx"),
        "tokenizer_file": "tokenizer.json",
        "tokenizer_sha256": sha256(args.out / "tokenizer.json"),
        "source_model": f"{args.model_dir or MODEL_ID}@{REVISION if not args.model_dir else 'local'}",
        "max_length": 300,
        "score": "logit (sigmoid 이전 값). 라벨별 점수가 기준값 이상이면 차단",
        "labels": LABELS,
        "thresholds": thresholds,
    }
    (args.out / "model_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: meta[k] for k in ("version", "model_sha256", "tokenizer_sha256")}, indent=2))


if __name__ == "__main__":
    main()
