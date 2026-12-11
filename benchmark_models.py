"""Run versioned classification benchmarks across available decision backends."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

import structure_data as sd
import visualize_results
from systemone_backends import detect, get_backend

TEST_VERSION = 3
ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
FACTS = ROOT / "data" / "computer_systems_facts.json"
REFERENCE = ROOT / "data" / "computer_systems_structured.json"
TAXONOMY = ROOT / "data" / "computer_systems_taxonomy.json"
REPORT = RESULTS / "model_comparison.html"


def result_path(model: str) -> Path:
    # A local asset is identified by its filename, never by its machine-specific path.
    display_name = Path(model).name if model.lower().endswith(".litertlm") else model
    slug = re.sub(r"[^a-z0-9]+", "_", display_name.lower()).strip("_") or "model"
    return RESULTS / f"results_v{TEST_VERSION}_{slug}.json"


def available_models(host: str) -> list[str]:
    """Return installed Ollama models plus the configured Gemini and LiteRT models."""
    names = ["gemini-decision-1"]
    model_dir = Path(__import__("os").environ.get("MEDIAPIPE_MODEL_DIR", ROOT))
    if model_dir.is_file() and model_dir.suffix.lower() == ".litertlm":
        names.append(str(model_dir.resolve()))
    elif model_dir.is_dir():
        names.extend(str(p.resolve()) for p in model_dir.glob("*.litertlm"))
    import ollama
    client = ollama.Client(host=host)
    # EmbeddingGemma is an embedding model, not an Ollama System One decider. Its
    # supported benchmark route is the local MediaPipe .litertlm asset above.
    names.extend(
        name for m in client.list().models
        if (name := (m.model or m.name)) and "embeddinggemma" not in name.lower()
    )
    return sorted(set(names))


def run_all(host: str = sd.DEFAULT_HOST, progress: Callable[[str], None] | None = None) -> dict:
    """Run missing v3 results sequentially and refresh the HTML comparison."""
    RESULTS.mkdir(parents=True, exist_ok=True)
    data = sd.read_input(str(FACTS))
    tax_doc = json.loads(TAXONOMY.read_text(encoding="utf-8"))
    taxonomy = tax_doc.get("taxonomy", tax_doc.get("categories"))
    sd.validate_taxonomy(taxonomy)
    models = available_models(host)
    summary = {"version": TEST_VERSION, "completed": [], "skipped": [], "failed": []}
    for model in models:
        target = result_path(model)
        if target.exists():
            summary["skipped"].append(model)
            if progress:
                progress(f"Skipped {model}: v{TEST_VERSION} result already exists.")
            continue
        if progress:
            progress(f"Testing {model}…")
        try:
            kind, _ = detect(model)
            client = get_backend(model, host=host if kind == "ollama" else None)
            result = sd.structure_data(data, client=client, model=model, taxonomy=taxonomy)
            target.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            summary["completed"].append(model)
            if progress:
                progress(f"Saved {target.name}.")
        except Exception as exc:
            summary["failed"].append({"model": model, "error": str(exc)})
            if progress:
                progress(f"Could not test {model}: {exc}")
    visualize_results.render(REFERENCE, RESULTS, REPORT, version=TEST_VERSION)
    summary["report"] = str(REPORT)
    return summary
