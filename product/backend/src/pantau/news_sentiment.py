"""Explicit, local-only Indonesian headline sentiment inference; never downloads at runtime."""

import hashlib
import math
from functools import lru_cache
from pathlib import Path
from threading import Lock

from pantau.settings import PRODUCT

MODEL_REVISION = "b9dfad9917deabe4c89cd783891ca8154f626d1e"
MODEL_NAME = "izzanfr/telaah-indonesian-sentiment-onnx"
MODEL_DIR = PRODUCT / ".local/models/indonesian-sentiment-b9dfad9"
MODEL_HASH = "72f66fa698bdd7bbd2bc1d8a7a5edf18c51a08ceb49cdc1b7820ae475419686a"
TOKENIZER_HASH = "d01ab9b1409c34a83d06adb07cce090fd14a3a1c2b5545ad3500e682ac2e87b5"
THRESHOLD = 0.80  # Heuristic, not calibrated for news headlines or brand-directed sentiment.
LOCK = Lock()


class SentimentUnavailable(Exception):
    pass


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


@lru_cache(maxsize=1)
def _load_model():
    model = MODEL_DIR / "onnx/model_quantized.onnx"
    tokenizer = MODEL_DIR / "tokenizer.json"
    try:
        if _sha256(model) != MODEL_HASH or _sha256(tokenizer) != TOKENIZER_HASH:
            raise SentimentUnavailable("MODEL_INTEGRITY")
        import onnxruntime as ort
        from tokenizers import Tokenizer

        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(str(model), sess_options=options, providers=["CPUExecutionProvider"])
        encoder = Tokenizer.from_file(str(tokenizer))
        encoder.enable_truncation(max_length=510)
        return session, encoder
    except SentimentUnavailable:
        raise
    except Exception:
        raise SentimentUnavailable("MODEL_NOT_AVAILABLE") from None


def analyze_headline(text: str, basis: str = "title") -> dict:
    import numpy as np

    if not text.strip():
        raise SentimentUnavailable("EMPTY_TEXT")
    try:
        with LOCK:
            session, encoder = _load_model()
            encoded = encoder.encode(text, add_special_tokens=False)
            if not encoded.ids:
                raise SentimentUnavailable("EMPTY_TEXT")
            logits = session.run(
                ["logits"],
                {
                    "input_ids": np.array([encoded.ids], dtype=np.int64),
                    "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
                },
            )[0][0]
        if len(logits) != 3 or not np.isfinite(logits).all():
            raise SentimentUnavailable("INVALID_MODEL_OUTPUT")
        weights = np.exp(logits - np.max(logits))
        probs = weights / np.sum(weights)
        confidence = float(np.max(probs))
        if not math.isfinite(confidence):
            raise SentimentUnavailable("INVALID_MODEL_OUTPUT")
        label = ("positive", "neutral", "negative")[int(np.argmax(probs))]
        return {
            "label": label if confidence >= THRESHOLD else "unknown",
            "confidence": confidence,
            "model": MODEL_NAME,
            "model_revision": MODEL_REVISION,
            "basis": basis,
            "target": "text_not_brand",
            "threshold": THRESHOLD,
            "calibrated": False,
        }
    except SentimentUnavailable:
        raise
    except Exception:
        raise SentimentUnavailable("MODEL_INFERENCE_FAILED") from None
