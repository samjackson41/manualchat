"""Export sentence-transformers models to ONNX for the serving image.

Run with torch + sentence-transformers installed. Writes ONNX model files and
their tokenizer.json files into ``backend/models/``, so the serving image can
carry onnxruntime alone — no torch, no sentence-transformers, no HuggingFace Hub
access at run time.
"""

import glob as _glob
import os
import shutil
from pathlib import Path

import torch
from sentence_transformers import CrossEncoder, SentenceTransformer


OUT = Path(__file__).resolve().parent / "models"
OUT.mkdir(parents=True, exist_ok=True)

HF_HOME = Path(os.environ.get("HF_HOME", os.path.expanduser("~/.cache/huggingface")))


def _find_tokenizer(slug: str) -> Path:
    """Find tokenizer.json in the HF cache for a model slug."""
    dirname = slug.replace("/", "--")
    pattern = str(HF_HOME / "hub" / f"models--{dirname}" / "snapshots" / "*" / "tokenizer.json")
    matches = sorted(_glob.glob(pattern))
    if not matches:
        raise FileNotFoundError(f"tokenizer.json not found for {slug} (looked in {pattern})")
    return Path(matches[-1])


def _export_cross_encoder():
    print("Exporting cross-encoder/ms-marco-MiniLM-L-6-v2 …")
    ce = CrossEncoder(
        "cross-encoder/ms-marco-MiniLM-L-6-v2",
        activation_fn=torch.nn.Sigmoid(),
    )
    model = ce.model
    model.eval()
    features = ce.tokenizer(
        ["dummy query"], ["dummy chunk"],
        padding=True, truncation=True, return_tensors="pt",
    )
    torch.onnx.export(
        model,
        (features["input_ids"], features["attention_mask"]),
        OUT / "cross_encoder.onnx",
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamic_axes={
            "input_ids": {0: "batch", 1: "sequence"},
            "attention_mask": {0: "batch", 1: "sequence"},
            "logits": {0: "batch"},
        },
        opset_version=17,
        dynamo=True,
    )
    shutil.copy2(
        _find_tokenizer("cross-encoder/ms-marco-MiniLM-L-6-v2"),
        OUT / "cross_encoder_tokenizer.json",
    )
    _print_sizes("cross_encoder")


def _export_bi_encoder():
    print("Exporting multi-qa-mpnet-base-dot-v1 …")
    m = SentenceTransformer("multi-qa-mpnet-base-dot-v1")
    raw_model = m._first_module().auto_model
    raw_model.eval()
    features = m.tokenizer(
        ["dummy query"], padding=True, truncation=True, return_tensors="pt",
    )
    torch.onnx.export(
        raw_model,
        (features["input_ids"], features["attention_mask"]),
        OUT / "bi_encoder.onnx",
        input_names=["input_ids", "attention_mask"],
        output_names=["last_hidden_state"],
        dynamic_axes={
            "input_ids": {0: "batch", 1: "sequence"},
            "attention_mask": {0: "batch", 1: "sequence"},
            "last_hidden_state": {0: "batch", 1: "sequence"},
        },
        opset_version=17,
        dynamo=True,
    )
    shutil.copy2(
        _find_tokenizer("sentence-transformers/multi-qa-mpnet-base-dot-v1"),
        OUT / "bi_encoder_tokenizer.json",
    )
    _print_sizes("bi_encoder")


def _print_sizes(name: str):
    onnx = OUT / f"{name}.onnx"
    data = OUT / f"{name}.onnx.data"
    print(f"  {onnx.name}  {os.path.getsize(onnx) / 1048576:.1f} MiB")
    if data.exists():
        print(f"  {data.name}  {os.path.getsize(data) / 1048576:.1f} MiB")


if __name__ == "__main__":
    _export_cross_encoder()
    _export_bi_encoder()
    print("Done.")