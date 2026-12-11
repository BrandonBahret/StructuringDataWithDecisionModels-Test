#!/usr/bin/env python3
"""Classify raw facts into fixed category, subcategory, and attribute labels."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from systemone_backends import detect, get_backend


DEFAULT_MODEL = "nimble"
DEFAULT_HOST = "http://localhost:11434"
_TAXONOMY_PATH = Path(__file__).with_name("data") / "computer_systems_taxonomy.json"
_TAXONOMY_DOCUMENT = json.loads(_TAXONOMY_PATH.read_text(encoding="utf-8"))
DEFAULT_TAXONOMY = _TAXONOMY_DOCUMENT.get("categories", _TAXONOMY_DOCUMENT)


def _answer_value(answer: Any, key: str, default=None):
    """Read a field from an ollama-python response model or mapping."""
    if isinstance(answer, dict):
        return answer.get(key, default)
    return getattr(answer, key, default)


def _choice(client, model: str, state: str, question: str,
            options: dict[str, str]) -> str:
    if not 2 <= len(options) <= 26:
        raise ValueError("Each decision question must offer between 2 and 26 choices")
    spec = {"selection": {
            "type": "choice",
            "instructions": question,
            "criteria": options,
        }}
    if hasattr(client, "ask"):
        probabilities = client.ask(state, spec)["selection"]
        return max(options, key=lambda key: probabilities.get(key, float("-inf")))
    response = client.systemone(model=model, state=state, questions=spec)
    answers = _answer_value(response, "answers", {})
    answer = answers.get("selection") if isinstance(answers, dict) else None
    selected = _answer_value(answer, "choice")
    return selected


def _subcategories(spec: dict) -> dict:
    """Normalize legacy string subcategories and the labeled taxonomy format."""
    raw = spec.get("subcategories")
    if not isinstance(raw, dict):
        return {}
    return {
        key: value if isinstance(value, dict) else {"description": value}
        for key, value in raw.items()
    }


def validate_taxonomy(taxonomy: Any) -> None:
    if not isinstance(taxonomy, dict) or len(taxonomy) < 2:
        raise ValueError("schema.taxonomy must define at least two categories")
    if len(taxonomy) > 26:
        raise ValueError("The top-level taxonomy cannot exceed 26 categories")
    for category, spec in taxonomy.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("subcategories"), dict):
            raise ValueError(f"Category {category!r} needs a subcategories object")
        subs = _subcategories(spec)
        if not 2 <= len(subs) <= 26:
            raise ValueError(f"Category {category!r} must have between 2 and 26 subcategories")
        for subcategory, sub_spec in subs.items():
            labels = sub_spec.get("labels")
            if labels is not None:
                if not isinstance(labels, dict) or not 2 <= len(labels) <= 26:
                    raise ValueError(f"Subcategory {category!r}/{subcategory!r} must define between 2 and 26 labels")
                if not all(isinstance(v, str) for v in labels.values()):
                    raise ValueError(f"Labels in {category!r}/{subcategory!r} must have string descriptions")


def structure_record(client, model: str, record: dict[str, Any], taxonomy: dict) -> dict[str, Any]:
    text = record.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("record is missing non-empty text")

    categories = {k: v.get("description", k) for k, v in taxonomy.items()}
    cat_key = _choice(
        client, model, text,
        "Choose the single best top-level category for the main idea of this note.",
        categories,
    )
    if cat_key not in taxonomy:
        raise ValueError(f"Model returned unknown category {cat_key!r}")

    category = taxonomy[cat_key]
    subcategories = _subcategories(category)
    sub_key = _choice(
        client, model, text,
        f"Within the selected category {cat_key!r} ({category.get('description', '')}), "
        "choose the single best subcategory for the main idea of this note.",
        {k: v.get("description", k) for k, v in subcategories.items()},
    )
    if sub_key not in subcategories:
        raise ValueError(f"Model returned unknown subcategory {sub_key!r} for {cat_key!r}")

    labels = subcategories[sub_key].get("labels")
    label_key = None
    if labels:
        label_key = _choice(
            client, model, text,
            f"Within {cat_key!r}/{sub_key!r}, choose the single best fixed attribute label for this fact. "
            "Classify the supplied text; do not rewrite, extract, or normalize its contents.",
            labels,
        )
        if label_key not in labels:
            raise ValueError(f"Model returned unknown label {label_key!r} for {cat_key!r}/{sub_key!r}")

    return {"detail": text, "category": cat_key, "subcategory": sub_key, "label": label_key}


def structure_data(data: dict[str, Any], client=None, model: str = DEFAULT_MODEL,
                   progress=None, cancel=None,
                   taxonomy: dict[str, Any] | None = None) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
        raise ValueError("Input must be an object containing a records list")
    schema = data.get("schema", {})
    taxonomy = taxonomy or (schema.get("taxonomy") if isinstance(schema, dict) else None) or DEFAULT_TAXONOMY
    validate_taxonomy(taxonomy)
    if client is None:
        kind, _ = detect(model)
        client = get_backend(model, host=DEFAULT_HOST if kind == "ollama" else None)

    output = {}
    for category, spec in taxonomy.items():
        output[category] = {}
        for subcategory, sub_spec in _subcategories(spec).items():
            labels = sub_spec.get("labels")
            output[category][subcategory] = {label: [] for label in labels} if labels else []
    records = data["records"]
    for index, record in enumerate(records, start=1):
        if cancel and cancel():
            break
        if isinstance(record, str):
            record = {"text": record}
        if not isinstance(record, dict):
            raise ValueError(f"records[{index - 1}] must be an object or string")
        result = structure_record(client, model, record, taxonomy)
        cat_key = result.pop("category")
        sub_key = result.pop("subcategory")
        label_key = result.pop("label")
        if cat_key not in output or sub_key not in output[cat_key]:
            raise ValueError(f"Cannot place model decision {cat_key!r}/{sub_key!r} in the taxonomy")
        if label_key is None:
            output[cat_key][sub_key].append(result["detail"])
        else:
            if label_key not in output[cat_key][sub_key]:
                raise ValueError(f"Cannot place model decision {cat_key!r}/{sub_key!r}/{label_key!r} in the taxonomy")
            output[cat_key][sub_key][label_key].append(result["detail"])
        if progress:
            progress(index, len(records))

    return output


def read_input(path: str) -> dict[str, Any]:
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    if path.lower().endswith(".jsonl"):
        return {"records": [json.loads(line) for line in raw.splitlines() if line.strip()]}
    parsed = json.loads(raw)
    if isinstance(parsed, list):
        return {"records": parsed}
    return parsed


def main() -> None:
    parser = argparse.ArgumentParser(description="Classify facts into category → subcategory → attribute JSON using a System One backend")
    parser.add_argument("input", help="Input JSON/JSONL file, or - for stdin")
    parser.add_argument("--model", required=True, help="Ollama model, Gemini model, or .litertlm file/path")
    parser.add_argument("--host", default=DEFAULT_HOST, help="Ollama server URL (or Gemini API base URL)")
    parser.add_argument("--taxonomy", help="JSON file defining fixed category, subcategory, and attribute choices")
    parser.add_argument("--out", help="Write result to this JSON file instead of stdout")
    args = parser.parse_args()
    try:
        kind, _ = detect(args.model)
        client = get_backend(args.model, host=args.host if kind == "ollama" else None)
        taxonomy = None
        if args.taxonomy:
            taxonomy_data = json.loads(Path(args.taxonomy).read_text(encoding="utf-8"))
            taxonomy = taxonomy_data.get("taxonomy", taxonomy_data.get("categories"))
            if not isinstance(taxonomy, dict):
                raise ValueError("Taxonomy file must contain a 'taxonomy' or 'categories' object")
        result = structure_data(read_input(args.input), client=client, model=args.model,
                                progress=lambda i, n: print(f"{i}/{n}", file=sys.stderr),
                                taxonomy=taxonomy)
        rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
        if args.out:
            Path(args.out).write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except (ValueError, OSError, json.JSONDecodeError, RuntimeError) as exc:
        parser.exit(2, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
