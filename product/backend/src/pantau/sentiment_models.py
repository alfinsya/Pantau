"""Offline three-class sentiment inference with pinned, integrity-checked artifacts."""

import hashlib
from datetime import datetime, timezone
from functools import lru_cache

import numpy as np

from pantau.errors import ApiError
from pantau.settings import PRODUCT

ENGLISH_REVISION = "f3ec4d0925f90c3ca7ee7814f52d6ee7cf180445"
ENGLISH_SHA = "046f7e4cc46b399558fa9b2de966f6b0d42c69e4b01f582bfb4099b01a0bb5d7"
ENGLISH_TOKENIZER_GIT_SHA = "a9ab304f6bc9188f26f4935faf82c7c42e856832"


@lru_cache(maxsize=1)
def english_model():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    folder = PRODUCT / ".local/models/english-sentiment-f3ec4d0"
    try:
        model = (folder / "onnx/model_quantized.onnx").read_bytes()
        tokenizer = (folder / "tokenizer.json").read_bytes()
        if (
            hashlib.sha256(model).hexdigest() != ENGLISH_SHA
            or hashlib.sha1(f"blob {len(tokenizer)}\0".encode() + tokenizer).hexdigest()
            != ENGLISH_TOKENIZER_GIT_SHA
        ):
            raise ValueError
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        session = ort.InferenceSession(model, sess_options=options, providers=["CPUExecutionProvider"])
        encoder = Tokenizer.from_str(tokenizer.decode())
        encoder.enable_truncation(max_length=512)
        return session, encoder
    except Exception:
        raise ApiError(
            503,
            "SENTIMENT_MODEL_UNAVAILABLE",
            "Model English belum terpasang atau checksum tidak valid; jalankan installer model eksplisit.",
        ) from None


def analyze(text, language):
    if language not in {"id", "en"} or not isinstance(text, str) or not text.strip():
        raise ApiError(422, "SENTIMENT_INPUT_INVALID", "Pilih bahasa id/en dan kolom teks yang tidak kosong.")
    if language == "id":
        from pantau.news_sentiment import SentimentUnavailable, analyze_headline

        try:
            result = analyze_headline(text[:10000], "dataset_text")
        except SentimentUnavailable:
            raise ApiError(
                503, "SENTIMENT_MODEL_UNAVAILABLE", "Model Indonesia belum tersedia atau inference gagal."
            ) from None
    else:
        session, encoder = english_model()
        normalized = " ".join(
            "@user" if word.startswith("@") and len(word) > 1 else "http" if word.startswith("http") else word
            for word in text[:10000].split()
        )
        encoded = encoder.encode(normalized, add_special_tokens=True)
        feeds = {
            "input_ids": np.array([encoded.ids], dtype=np.int64),
            "attention_mask": np.array([encoded.attention_mask], dtype=np.int64),
            "token_type_ids": np.array([encoded.type_ids], dtype=np.int64),
        }
        logits = session.run(None, {v.name: feeds[v.name] for v in session.get_inputs()})[0][0]
        if len(logits) != 3 or not np.isfinite(logits).all():
            raise ApiError(503, "SENTIMENT_OUTPUT_INVALID", "Output model tidak valid.")
        scores = np.exp(logits - np.max(logits))
        scores = scores / scores.sum()
        index = int(np.argmax(scores))
        result = {
            "label": ("negative", "neutral", "positive")[index],
            "confidence": float(scores[index]),
            "probabilities": dict(zip(["negative", "neutral", "positive"], map(float, scores), strict=True)),
            "model": "Xenova/twitter-roberta-base-sentiment-latest",
            "model_revision": ENGLISH_REVISION,
            "target": "text_not_entity",
            "calibrated": False,
        }
    return result | {
        "inference_timestamp": datetime.now(timezone.utc).isoformat(),
        "language": language,
        "input_hash": hashlib.sha256(text.encode()).hexdigest(),
        "input_truncated_at_characters": 10000,
        "confidence_definition": "uncalibrated_model_output_not_accuracy",
    }


def apply_sentiment(rows, column, options):
    language = options.get("language", "id")
    batch = options.get("batch_size", 32)
    if type(batch) is not int or not 1 <= batch <= 64 or language not in {"id", "en"}:
        raise ValueError("INVALID_SENTIMENT_OPTIONS")
    from pantau.news_sentiment import MODEL_REVISION

    model_revision = MODEL_REVISION if language == "id" else ENGLISH_REVISION
    candidates = []
    eligible = 0
    for i, row in enumerate(rows):
        content = row.get(column)
        if (
            not isinstance(content, str)
            or not content.strip()
            or row.get("sentiment_basis") == "manual_correction"
        ):
            continue
        eligible += 1
        previous = row.get("sentiment_inference") or {}
        if (
            not isinstance(previous, dict)
            or previous.get("model_revision") != model_revision
            or previous.get("input_hash") != hashlib.sha256(content.encode()).hexdigest()
        ):
            candidates.append(i)
    output = [dict(row) for row in rows]
    for i in candidates[:batch]:
        result = analyze(rows[i][column], language)
        output[i].update(
            {
                "sentiment": result["label"],
                "sentiment_confidence": result["confidence"],
                "sentiment_inference": result,
                "sentiment_basis": "pretrained_text_sentiment_not_entity_sentiment",
            }
        )
        # A text classifier cannot establish sentiment towards each mentioned entity.
        entities = (
            rows[i].get("entities")
            if isinstance(rows[i].get("entities"), list)
            else [rows[i].get("entity")]
            if rows[i].get("entity")
            else []
        )
        output[i]["entity_sentiment"] = {
            str(e)[:100]: (
                rows[i].get("entity_sentiment", {}).get(e)
                if isinstance(rows[i].get("entity_sentiment"), dict)
                and isinstance(rows[i]["entity_sentiment"].get(e), dict)
                and rows[i]["entity_sentiment"][e].get("basis") == "manual_correction"
                else {"label": "unknown", "basis": "entity_target_not_established_by_text_classifier"}
            )
            for e in entities[:20]
            if isinstance(e, str)
        }
    return output, {
        "sentiment_processed": min(len(candidates), batch),
        "sentiment_remaining": max(0, len(candidates) - batch),
        "sentiment_completed": eligible - max(0, len(candidates) - batch),
        "sentiment_eligible": eligible,
        "sentiment_excluded_rows": len(rows) - eligible,
        "model_revision": model_revision,
        "language": language,
    }
