"""Readable names and links for the model keys in results_v<N>_<key>.json filenames.

To add a model, add one entry. Unknown keys still render, under their raw name.
"""

from __future__ import annotations

from typing import Any

_OLLAMA = "https://ollama.com/library/"


def _model(name: str, maker: str, *links: tuple[str, str], detail: str = "") -> dict[str, Any]:
    return {"name": name, "maker": maker, "detail": detail, "links": list(links)}


MODELS: dict[str, dict[str, Any]] = {
    "d1_3b": _model("d1 3B", "Liquid AI", ("Ollama", _OLLAMA + "d1")),
    "d1_omni_600m": _model("d1-omni 600M", "Liquid AI", ("Ollama", _OLLAMA + "d1-omni")),
    "d3_2b": _model("d3 2B", "vLLM Semantic Router", ("Ollama", _OLLAMA + "d3")),
    "embeddinggemma_2_740m_litertlm": _model(
        "EmbeddingGemma 2 740M", "Google",
        ("Hugging Face", "https://huggingface.co/litert-community/embeddinggemma-2-740m-litert-lm"),
        ("MediaPipe", "https://developers.google.com/edge/mediapipe/solutions/decision/decision_maker"),
    ),
    "gemini_decision_1": _model(
        "Gemini Decision 1", "Google",
        ("Gemini API", "https://aistudio.google.com/docs/models/gemini-decision-1"),
    ),
    "kev_9b_q4_k_m": _model("Kev 9B", "Jared Palmer", ("Ollama", _OLLAMA + "kev"), detail="Q4_K_M"),
    "laya_latest": _model("Laya 421M", "Convai Innovations", ("Ollama", _OLLAMA + "laya")),
    "tev1_4b": _model("Tev1 4B", "Together AI", ("Ollama", _OLLAMA + "tev1")),
}


def model_info(key: str) -> dict[str, Any]:
    return MODELS.get(key) or _model(key, "")
