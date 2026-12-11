#!/usr/bin/env python3
"""Compare nested model classifications with the hand-labeled reference."""

from __future__ import annotations

import argparse
import html
import json
import math
from pathlib import Path
from typing import Any

from model_names import model_info


def read_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def flatten(tree: dict[str, Any]) -> dict[str, tuple[str, str, str]]:
    """Map each fact string to its category, subcategory, and label path."""
    found: dict[str, tuple[str, str, str]] = {}
    duplicates: list[str] = []
    for category, subcategories in tree.items():
        if not isinstance(subcategories, dict):
            continue
        for subcategory, labels in subcategories.items():
            if not isinstance(labels, dict):
                continue
            for label, facts in labels.items():
                if not isinstance(facts, list):
                    continue
                for fact in facts:
                    if not isinstance(fact, str):
                        continue
                    if fact in found:
                        duplicates.append(fact)
                    found[fact] = (category, subcategory, label)
    if duplicates:
        raise ValueError(f"Duplicate fact IDs in nested data: {duplicates[:5]}")
    return found


def score(reference: dict[str, tuple[str, str, str]], predicted: dict[str, tuple[str, str, str]]) -> dict[str, Any]:
    total = len(reference)
    cat = sub = label = points = 0
    missing = extra = wrong_cat = wrong_sub = 0
    for fact, expected in reference.items():
        actual = predicted.get(fact)
        if actual is None:
            missing += 1
            continue
        is_cat = actual[0] == expected[0]
        is_sub = is_cat and actual[1] == expected[1]
        is_label = is_sub and actual[2] == expected[2]
        cat += is_cat
        sub += is_sub
        label += is_label
        points += 2 * is_cat + is_sub + is_label
        wrong_cat += not is_cat
        wrong_sub += is_cat and not is_sub
    extra = len(predicted.keys() - reference.keys())
    return {"total": total, "category": cat, "subcategory": sub, "label": label,
            "points": points, "missing": missing, "extra": extra,
            "wrong_cat": wrong_cat, "wrong_sub": wrong_sub}


def pct(n: int, d: int) -> float:
    return 100 * n / d if d else 0.0


# --------------------------------------------------------------------------- #
# Formatting helpers
# --------------------------------------------------------------------------- #

def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def display(key: str) -> str:
    return model_info(key)["name"]


def model_links(key: str) -> str:
    return " &middot; ".join(
        f'<a class="mlink" href="{esc(url)}" target="_blank" rel="noopener" '
        f'aria-label="{esc(display(key))} on {esc(label)}">{esc(label)}</a>'
        for label, url in model_info(key)["links"]
    )


def model_meta(key: str) -> str:
    info = model_info(key)
    parts = [esc(x) for x in (info["maker"], info["detail"]) if x]
    if info["links"]:
        parts.append(model_links(key))
    return " &middot; ".join(parts)


def fmt_pp(change: float) -> str:
    rounded = round(change, 1)
    return "0.0 pp" if rounded == 0 else f"{rounded:+.1f} pp"


def direction(change: float) -> str:
    rounded = round(change, 1)
    return "up" if rounded > 0 else "down" if rounded < 0 else "flat"


def weighted(metrics: dict[str, Any]) -> float:
    return pct(metrics["points"], 4 * metrics["total"])


# --------------------------------------------------------------------------- #
# Section 1: where every fact ended up, per model (latest version)
# --------------------------------------------------------------------------- #

# (key, css class, legend title, tooltip description, error phrase for the headline)
OUTCOMES = (
    ("exact", "exact", "Correct", "Category, subcategory and label all right", ""),
    ("wrong_label", "wlabel", "Wrong label", "Right subcategory, wrong label", "the right subcategory but the wrong label"),
    ("wrong_sub", "wsub", "Wrong subcategory", "Right category, wrong subcategory", "the right category but the wrong subcategory"),
    ("wrong_cat", "wcat", "Wrong category", "Placed in the wrong category", "the wrong category"),
    ("missing", "miss", "Missing", "Not returned by the model", "not returned at all"),
)


def outcomes(m: dict[str, Any]) -> dict[str, int]:
    """Split the reference facts into mutually exclusive outcomes that sum to m['total']."""
    return {
        "exact": m["label"],
        "wrong_label": m["subcategory"] - m["label"],
        "wrong_sub": m["category"] - m["subcategory"],
        "wrong_cat": m["wrong_cat"],
        "missing": m["missing"],
    }


def render_breakdown(models: list[dict[str, Any]]) -> str:
    rows = []
    for m in models:
        n, key_name = m["total"], m["name"]
        name = display(key_name)
        counts = outcomes(m)
        segments = []
        for key, css, title, desc, _phrase in OUTCOMES:
            count = counts[key]
            if not count:
                continue
            share = pct(count, n)
            tip = f"<b>{esc(name)}</b><div class='tsub'>{desc}</div>{count} of {n} facts &middot; {share:.1f}%"
            text = str(count) if share >= 6 else ""
            segments.append(
                f'<div class="seg {css}" tabindex="0" style="flex-grow:{count}" data-tip="{esc(tip)}">{text}</div>'
            )
        extra = f'<small>+{m["extra"]} unknown extra{"s" if m["extra"] != 1 else ""}</small>' if m["extra"] else ""
        score_tip = (
            f"<b>{esc(name)}</b><div class='tsub'>Weighted score</div>"
            f"{m['points']} of {4 * n} points<br>"
            "<span class='tsub'>Per fact: 2 for category, 1 for subcategory, 1 for label</span>"
        )
        rows.append(
            f'<div class="barrow" data-model="{esc(key_name)}" role="button" tabindex="0" aria-label="Preview product page for {esc(name)}">'
            f'<div class="bname"><b title="{esc(key_name)}">{esc(name)}</b><small>{model_meta(key_name)}</small>{extra}</div>'
            f'<div class="stack">{"".join(segments)}</div>'
            f'<b class="score" tabindex="0" data-tip="{esc(score_tip)}">{weighted(m):.1f}%</b></div>'
        )
    legend = "".join(f'<span><i class="sw {css}"></i>{title}</span>' for _k, css, title, _d, _p in OUTCOMES)
    hint = '<span class="hint">Click a model to preview its parsed product page</span>'
    return f'<div class="legend">{legend}{hint}</div><div class="bars">{"".join(rows)}</div>'


def breakdown_headline(models: list[dict[str, Any]]) -> str:
    totals = {key: sum(outcomes(m)[key] for m in models) for key, *_ in OUTCOMES}
    errors = {key: count for key, count in totals.items() if key != "exact"}
    all_errors = sum(errors.values())
    if all_errors == 0:
        return "Every model classified every fact exactly right"
    top = max(OUTCOMES[1:], key=lambda o: errors[o[0]])
    return f"The most common error is {top[4]} ({errors[top[0]]} of {all_errors} errors)"


# --------------------------------------------------------------------------- #
# Section 2: one small chart per model, same scale, all versions
# --------------------------------------------------------------------------- #

def version_tip(model: str, versions: list[str], scores: dict[str, dict[str, Any]], current: str) -> str:
    history, previous = [], None
    for v in versions:
        value = scores[v][model]["score"]
        delta = "" if previous is None else fmt_pp(value - previous)
        cls = ' class="cur"' if v == current else ""
        history.append(f"<tr{cls}><td>v{v}</td><td>{value:.1f}%</td><td>{delta}</td></tr>")
        previous = value
    m = scores[current][model]
    n = m["total"]
    counts = outcomes(m)
    parts = "".join(
        f"<tr><td>{title}</td><td>{counts[key]} / {n}</td><td>{pct(counts[key], n):.1f}%</td></tr>"
        for key, _css, title, _desc, _p in OUTCOMES
    )
    return (
        f"<b>{esc(display(model))}</b><table>{''.join(history)}</table>"
        f"<div class='tsub'>v{current} facts</div><table>{parts}</table>"
    )


W, H = 260, 150
PAD_L, PAD_R, PAD_T, PAD_B = 48, 18, 24, 30


def render_version_chart(versions: list[str], scores: dict[str, dict[str, Any]], models: list[str]) -> str:
    all_values = [scores[v][m]["score"] for v in versions for m in models]
    lo = max(0, math.floor((min(all_values) - 6) / 10) * 10)
    hi = 100
    plot_h = H - PAD_T - PAD_B
    count = len(versions)

    def x_of(i: int) -> float:
        inner = 14
        return PAD_L + inner + (W - PAD_L - PAD_R - 2 * inner) * (i / (count - 1) if count > 1 else 0.5)

    def y_of(value: float) -> float:
        return PAD_T + (hi - value) / (hi - lo) * plot_h

    grid = []
    for tick in sorted({lo, (lo + hi) / 2, hi}):
        y = y_of(tick)
        grid.append(f'<line class="g" x1="{PAD_L - 6}" x2="{W - PAD_R + 6}" y1="{y:.1f}" y2="{y:.1f}"/>')
        grid.append(f'<text class="tk" x="{PAD_L - 12}" y="{y + 4:.1f}" text-anchor="end">{tick:g}%</text>')
    xlabels = "".join(
        f'<text class="tk" x="{x_of(i):.1f}" y="{H - 6}" text-anchor="middle">v{v}</text>'
        for i, v in enumerate(versions)
    )

    cards, directions = [], set()
    for model in models:
        values = [scores[v][model]["score"] for v in versions]
        change = values[-1] - values[0]
        d = direction(change)
        directions.add(d)
        path = " ".join(f'{"M" if i == 0 else "L"}{x_of(i):.1f},{y_of(val):.1f}' for i, val in enumerate(values))
        points = []
        for i, (v, val) in enumerate(zip(versions, values)):
            neighbours = [values[j] for j in (i - 1, i + 1) if 0 <= j < count]
            below = bool(neighbours) and val < sum(neighbours) / len(neighbours)
            cx, cy = x_of(i), y_of(val)
            ly = cy + 17 if below else cy - 10
            is_last = i == count - 1
            tip = version_tip(model, versions, scores, v)
            points.append(
                f'<g class="pt{" last" if is_last else ""}" tabindex="0" data-version="{v}" aria-label="{esc(display(model))} v{v}: {val:.1f}%" '
                f'data-tip="{esc(tip)}"><circle class="hit" cx="{cx:.1f}" cy="{cy:.1f}" r="14"/>'
                f'<circle class="dotv" cx="{cx:.1f}" cy="{cy:.1f}" r="{5.5 if is_last else 4}"/>'
                f'<text class="val" x="{cx:.1f}" y="{ly:.1f}">{val:.1f}</text></g>'
            )
        cards.append(
            f'<div class="vcard {d}" role="button" tabindex="0" data-model="{esc(model)}" data-vlast="{values[-1]:.4f}" data-change="{change:.4f}">'
            f'<div class="vtop"><b title="{esc(model)}">{esc(display(model))}</b><span class="delta">{fmt_pp(change)}</span></div>'
            f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{esc(display(model))} score by version">'
            f'{"".join(grid)}<path class="ln" d="{path}"/>{"".join(points)}{xlabels}</svg></div>'
        )

    names = {"up": "Improved", "flat": "No change", "down": "Declined"}
    legend = "".join(f'<span><i class="sw {d}"></i>{names[d]}</span>' for d in ("up", "flat", "down") if d in directions)
    return (
        f'<div class="vhead"><div class="legend">{legend}</div>'
        '<div class="sorts"><span>Sort by</span>'
        '<button type="button" data-sort="vlast" aria-pressed="true">Latest score</button>'
        '<button type="button" data-sort="change" aria-pressed="false">Change</button></div></div>'
        f'<div class="vgrid">{"".join(cards)}</div>'
    )


def version_headline(versions: list[str], scores: dict[str, dict[str, Any]], models: list[str]) -> str:
    first, last = versions[0], versions[-1]
    changes = [scores[last][m]["score"] - scores[first][m]["score"] for m in models]
    n = len(models)
    up = sum(direction(c) == "up" for c in changes)
    mean = sum(changes) / n
    if up == n:
        lead = f"All {n} models improved"
    elif up == 0:
        lead = "No model improved"
    else:
        lead = f"{up} of {n} models improved"
    return f"{lead} from v{first} to v{last} ({fmt_pp(mean)} on average)"


def page_headline(models: list[dict[str, Any]], version: int) -> str:
    best = models[0]
    if len(models) == 1:
        return f'{display(best["name"])} scores {weighted(best):.1f}% on v{version}'
    worst = models[-1]
    return (
        f'{display(best["name"])} leads v{version} at {weighted(best):.1f}%; '
        f'{display(worst["name"])} trails at {weighted(worst):.1f}%'
    )


# --------------------------------------------------------------------------- #
# Scoring
# --------------------------------------------------------------------------- #

def version_metrics(reference: dict[str, tuple[str, str, str]], results_dir: Path) -> dict[str, dict[str, Any]]:
    """Score every result file, grouped by version and normalized model name."""
    versions: dict[str, dict[str, Any]] = {}
    for path in sorted(results_dir.glob("results_v*_*.json")):
        version, separator, model_name = path.stem.removeprefix("results_v").partition("_")
        if not separator or not version.isdigit():
            continue
        metrics = score(reference, flatten(read_json(path)))
        metrics["score"] = pct(metrics["points"], 4 * metrics["total"])
        versions.setdefault(version, {})[model_name] = metrics
    return versions


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #

CSS = """
:root{--bg:#f5f6f8;--card:#fff;--ink:#1c2230;--ink2:#566075;--ink3:#8691a3;--line:#e6e9ee;--grid:#e8ebf0;
--track:#edf0f4;--up:#1a6fe0;--flat:#8691a3;--down:#d4503f;--c1:#a8c9f5;--c2:#5a96e8;--c3:#1b57bb;
--hl:#eff4fc;--tipbg:#1c2230;--tipink:#fff;
--s1:#1b57bb;--s1ink:#fff;--s2:#5a96e8;--s2ink:#0b2a5c;--s3:#b4d0f7;--s3ink:#0b2a5c;--s4:#d4503f;--s4ink:#fff;--s5:#d9dde4;--s5b:#eceff3}
:root[data-theme=dark]{--bg:#14171c;--card:#1c2027;--ink:#eceff4;--ink2:#a4adbc;--ink3:#7b8595;
--line:#2b313b;--grid:#2b313b;--track:#272c35;--up:#5aa0ff;--flat:#7b8595;--down:#ff7a68;--c1:#2f4b75;--c2:#4f86d6;
--c3:#93c0ff;--hl:#222a37;--tipbg:#eceff4;--tipink:#14171c;
--s1:#6aa6ff;--s1ink:#06214a;--s2:#3b6db8;--s2ink:#fff;--s3:#2b4670;--s3ink:#dbe8ff;--s4:#ff7a68;--s4ink:#3a0d07;--s5:#3a414d;--s5b:#2c323c}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:1100px;margin:0 auto;padding:32px 20px 56px}
h1{font-size:26px;line-height:1.25;font-weight:650;margin:0 0 22px;overflow-wrap:anywhere}
h2{font-size:17px;line-height:1.35;font-weight:600;margin:0 0 16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:3px;padding:20px 22px;margin:0 0 18px}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:12px;color:var(--ink2)}
.legend span{display:inline-flex;align-items:center;gap:6px}
.card>.legend{margin-bottom:12px}
.hl{background:var(--hl)}

.barrow{display:grid;grid-template-columns:minmax(0,240px) minmax(0,1fr) 60px;gap:14px;align-items:center;padding:8px;border-radius:3px}
.bname b{display:block;font-weight:500;line-height:1.3;overflow-wrap:anywhere}
.bname small{display:block;font-size:12px;color:var(--ink3)}
.stack{display:flex;gap:2px;height:24px;min-width:0;border-radius:3px;overflow:hidden}
.seg{flex-basis:0;min-width:2px;display:flex;align-items:center;justify-content:center;font-size:12px;font-weight:600;
font-variant-numeric:tabular-nums;cursor:pointer;outline:none;overflow:hidden}
.seg:hover,.seg:focus-visible{filter:brightness(1.12);box-shadow:inset 0 0 0 2px var(--ink)}
.sw{display:inline-block;width:10px;height:10px;border-radius:3px}
.exact{background:var(--s1);color:var(--s1ink)}.wlabel{background:var(--s2);color:var(--s2ink)}
.wsub{background:var(--s3);color:var(--s3ink)}.wcat{background:var(--s4);color:var(--s4ink)}
.miss{background:repeating-linear-gradient(135deg,var(--s5) 0 3px,var(--s5b) 3px 6px);color:var(--ink)}
.sw.up{background:var(--up)}.sw.flat{background:var(--flat)}.sw.down{background:var(--down)}
.score{text-align:right;font-variant-numeric:tabular-nums;cursor:help;outline:none}

.vhead{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px 16px;margin-bottom:14px}
.vhead .legend{margin:0}
.sorts{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--ink2)}
.sorts button{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:3px;padding:5px 10px;cursor:pointer}
.sorts button:hover{background:var(--hl)}
.sorts button[aria-pressed=true]{background:var(--ink);color:var(--card);border-color:var(--ink)}
.vgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}
.vcard{border:1px solid var(--line);border-radius:3px;padding:12px 10px 4px;min-width:0}
.vcard.up{--c:var(--up)}.vcard.flat{--c:var(--flat)}.vcard.down{--c:var(--down)}
.vtop{display:flex;justify-content:space-between;align-items:baseline;gap:10px;padding:0 4px}
.vtop b{font-weight:600;overflow-wrap:anywhere;line-height:1.3}
.delta{font-variant-numeric:tabular-nums;font-weight:600;white-space:nowrap;color:var(--c)}
.vcard svg{display:block;width:100%;height:auto;margin-top:2px}
.g{stroke:var(--grid);stroke-width:1}
.tk{fill:var(--ink3);font-size:11px}
.ln{fill:none;stroke:var(--c);stroke-width:2.2;stroke-linecap:round;stroke-linejoin:round}
.pt{cursor:pointer;outline:none}
.pt .hit{fill:transparent}
.pt .dotv{fill:var(--c);stroke:var(--card);stroke-width:2;transition:transform .12s;transform-box:fill-box;transform-origin:center}
.pt:hover .dotv,.pt:focus-visible .dotv{transform:scale(1.4)}
.pt:focus-visible .hit{stroke:var(--c);stroke-width:1.5}
.val{fill:var(--ink3);font-size:11px;text-anchor:middle;font-variant-numeric:tabular-nums;paint-order:stroke;
stroke:var(--card);stroke-width:3px;stroke-linejoin:round}
.pt.last .val{fill:var(--ink);font-weight:600}

#tip{position:fixed;z-index:10;pointer-events:none;background:var(--tipbg);color:var(--tipink);padding:10px 12px;
border-radius:3px;font-size:12px;line-height:1.5;max-width:270px;box-shadow:0 6px 24px rgba(0,0,0,.2)}
#tip[hidden]{display:none}
#tip b{display:block;font-size:13px;margin-bottom:4px;overflow-wrap:anywhere}
#tip table{border-collapse:collapse;width:100%}
#tip td{padding:1px 0;text-align:left;border:0;font-variant-numeric:tabular-nums}
#tip td+td{text-align:right;padding-left:14px}
#tip td+td+td{opacity:.65;min-width:62px}
#tip tr.cur td{font-weight:700;opacity:1}
#tip .tsub{opacity:.65;margin:6px 0 2px}

@media(max-width:720px){
main{padding:20px 12px 40px}h1{font-size:21px}.card{padding:16px 14px}
.barrow{grid-template-columns:minmax(0,1fr) auto;gap:6px 12px}
.stack{grid-column:1/-1;order:3}
}
"""

JS = """
(function(){
const tip=document.getElementById('tip');
function show(el,x,y){tip.innerHTML=el.dataset.tip;tip.hidden=false;const r=tip.getBoundingClientRect();
let l=x+14,t=y+16;if(l+r.width>innerWidth-8)l=x-r.width-14;if(t+r.height>innerHeight-8)t=y-r.height-16;
tip.style.left=Math.max(8,l)+'px';tip.style.top=Math.max(8,t)+'px';}
function hide(){tip.hidden=true;}
function follow(e){const el=e.target.closest('[data-tip]');el?show(el,e.clientX,e.clientY):hide();}
document.addEventListener('pointermove',follow);
document.addEventListener('pointerdown',follow);
document.documentElement.addEventListener('pointerleave',hide);
document.addEventListener('focusin',e=>{const el=e.target.closest('[data-tip]');if(!el)return;
const r=el.getBoundingClientRect();show(el,r.left+r.width/2,r.bottom);});
document.addEventListener('focusout',hide);
window.addEventListener('scroll',hide,{passive:true});
function mark(m){document.querySelectorAll('[data-model]').forEach(n=>n.classList.toggle('hl',n.dataset.model===m));}
document.addEventListener('pointerover',e=>{const r=e.target.closest('[data-model]');mark(r?r.dataset.model:null);});
document.documentElement.addEventListener('pointerleave',()=>mark(null));
const buttons=document.querySelectorAll('[data-sort]');
buttons.forEach(b=>b.addEventListener('click',()=>{
const list=document.querySelector('.vgrid');const k=b.dataset.sort;
[...list.children].sort((a,c)=>(Number(c.dataset[k])-Number(a.dataset[k]))||(Number(c.dataset.vlast)-Number(a.dataset.vlast)))
.forEach(r=>list.appendChild(r));
buttons.forEach(x=>x.setAttribute('aria-pressed',String(x===b)));}));
})();
"""


# --------------------------------------------------------------------------- #
# Product-page preview: embedded data + dialog
# --------------------------------------------------------------------------- #

def label_map(tree: dict[str, Any]) -> dict[str, list[str]]:
    """Flatten a nested tree to {"category/subcategory/label": [facts]} (non-empty labels only)."""
    found: dict[str, list[str]] = {}
    for category, subcategories in tree.items():
        if not isinstance(subcategories, dict):
            continue
        for subcategory, labels in subcategories.items():
            if not isinstance(labels, dict):
                continue
            for label, facts in labels.items():
                if isinstance(facts, list):
                    kept = [f for f in facts if isinstance(f, str)]
                    if kept:
                        found[f"{category}/{subcategory}/{label}"] = kept
    return found


def build_taxonomy(taxonomy_path: Path | None, reference_tree: dict[str, Any]) -> list[dict[str, Any]]:
    """Ordered categories > subcategories > labels, from the taxonomy file or else the reference's own shape."""
    if taxonomy_path is not None and taxonomy_path.exists():
        raw = read_json(taxonomy_path)
        categories = raw.get("categories", raw)
        return [
            {"key": ck, "desc": cv.get("description", ""), "subs": [
                {"key": sk, "desc": sv.get("description", ""), "labels": [
                    {"key": lk, "desc": ld if isinstance(ld, str) else ""}
                    for lk, ld in (sv.get("labels") or {}).items()]}
                for sk, sv in (cv.get("subcategories") or {}).items()]}
            for ck, cv in categories.items()
        ]
    return [
        {"key": ck, "subs": [
            {"key": sk, "labels": [{"key": lk, "desc": ""} for lk in labels]}
            for sk, labels in subs.items() if isinstance(labels, dict)]}
        for ck, subs in reference_tree.items() if isinstance(subs, dict)
    ]


def collect_runs(results_dir: Path) -> dict[str, dict[str, dict[str, list[str]]]]:
    runs: dict[str, dict[str, dict[str, list[str]]]] = {}
    for path in sorted(results_dir.glob("results_v*_*.json")):
        version, separator, model = path.stem.removeprefix("results_v").partition("_")
        if separator and version.isdigit():
            runs.setdefault(model, {})[version] = label_map(read_json(path))
    return runs


DIALOG_HTML = """<aside id="pp" role="dialog" aria-modal="false" aria-label="Hydrated product website preview">
<div class="ppbar"><div class="ppt"><b id="ppname"></b><span id="ppscore"></span></div>
<div class="ppctl"><div class="seg2" id="ppver"></div>
<div class="seg2" id="ppmode"><button type="button" data-mode="0">As rendered</button><button type="button" data-mode="1">Marked against ground truth</button></div>
<button type="button" class="ppaction" id="ppfull" aria-label="Full screen" title="Full screen">
<svg class="e" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M9.5 2H14v4.5M6.5 14H2V9.5M14 2 9 7M2 14l5-5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>
<svg class="c" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M14 6.5H9.5V2M2 9.5h4.5V14M9.5 6.5 14 2M6.5 9.5 2 14" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg></button>
<button type="button" class="ppx" id="ppclose" aria-label="Hide preview">&times;</button></div></div>
<div class="ppsum" id="ppsum"></div>
<div class="ppframe"><div class="browser"><i></i><i></i><i></i><span>store.example.com/products/desktop-pc</span></div>
<div class="page" id="pppage"></div></div></aside>
<button type="button" id="pprestore" hidden>Show preview</button>"""

# Stand-in photo for the preview page (Best Buy listing, Dell OptiPlex bundle, SKU 12720323).
# Override with --product-image, or pass an empty string to show no photo.
DEFAULT_PRODUCT_IMAGE = (
    "https://pisces.bbystatic.com/image2/BestBuy_US/images/products/"
    "001ce646-2b38-4b7b-ab98-571d10a7c58b.jpg;maxHeight=1920;maxWidth=900?format=webp"
)

PAGE_CSS = """
.hint{margin-left:auto;color:var(--ink3)}
.barrow,.vcard{cursor:pointer}
.barrow:focus-visible,.vcard:focus-visible{outline:2px solid var(--ink3);outline-offset:1px}
.barrow.sel{background:var(--hl);box-shadow:inset 0 0 0 1px var(--ink3)}
.vcard.sel{border-color:var(--ink3);box-shadow:0 0 0 1px var(--ink3)}
html.lock{overflow:hidden}
:root{--okbg:#e5f4ea;--okink:#14532d;--misbg:#fde8e4;--misink:#8a2a1d;--exbg:#fff1d0;--exink:#6b4800}
:root[data-theme=dark]{--okbg:#173a26;--okink:#a7e6bf;--misbg:#4a211c;--misink:#ffb9ad;--exbg:#443512;--exink:#ffd98a}

/* docked preview, with an optional full-screen view */
#pp{display:none;flex-direction:column;position:fixed;inset:0;z-index:20;background:var(--card);overflow:hidden}
#pp.open{display:flex}
#pp.full{position:fixed!important;inset:0!important;z-index:30!important;width:100vw;height:100vh;height:100dvh!important;border:0!important;border-radius:0!important}
.ppbar{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px 16px;padding:12px 16px;border-bottom:1px solid var(--line)}
.ppt{display:flex;align-items:baseline;gap:10px;min-width:0;flex-wrap:wrap}.ppt b{font-size:16px;overflow-wrap:anywhere}.ppt span{color:var(--ink2);font-size:13px}
.ppctl{display:flex;align-items:center;flex-wrap:wrap;gap:8px}
.seg2{display:inline-flex;border:1px solid var(--line);border-radius:3px;overflow:hidden}
.seg2 button{font:inherit;font-size:12px;padding:6px 11px;border:0;background:var(--card);color:var(--ink);cursor:pointer}
.seg2 button+button{border-left:1px solid var(--line)}
.seg2 button:hover{background:var(--hl)}
.seg2 button[aria-pressed=true]{background:var(--ink);color:var(--card)}
.ppx{font:inherit;font-size:20px;line-height:1;width:32px;height:32px;border:1px solid var(--line);border-radius:3px;background:var(--card);color:var(--ink);cursor:pointer}
.ppaction,#pprestore{font:inherit;font-size:12px;padding:6px 11px;border:1px solid var(--line);border-radius:3px;background:var(--card);color:var(--ink);cursor:pointer}
.ppaction:hover,#pprestore:hover{background:var(--hl)}
#pprestore{position:fixed;right:18px;bottom:18px;z-index:25;box-shadow:0 4px 18px rgba(0,0,0,.18)}
#ppfull{display:none;width:32px;height:32px;padding:0;place-items:center}#ppfull .c{display:none}
#pp.full #ppfull .c{display:block}#pp.full #ppfull .e{display:none}
.ppsum{display:flex;flex-wrap:wrap;gap:8px;padding:10px 16px;font-size:12px;border-bottom:1px solid var(--line)}
.sm{padding:3px 9px;border-radius:3px;background:var(--track);color:var(--ink2)}
.sm.good{background:var(--okbg);color:var(--okink)}.sm.bad{background:var(--misbg);color:var(--misink)}.sm.warn{background:var(--exbg);color:var(--exink)}
.ppframe{flex:1;min-height:0;display:flex;flex-direction:column;padding:14px;background:var(--bg);container-type:inline-size}
.browser{display:flex;align-items:center;gap:6px;padding:9px 12px;background:var(--track);border:1px solid var(--line);border-bottom:0;border-radius:3px 3px 0 0}
.browser i{width:10px;height:10px;border-radius:50%;background:var(--ink3);opacity:.4}
.browser span{flex:1;margin:0 8px 0 10px;padding:4px 12px;border-radius:3px;background:var(--bg);color:var(--ink3);font-size:11px;text-align:center}
@media(min-width:1180px){
#ppfull{display:grid}#ppclose{display:none}
#pp{position:relative;inset:auto;z-index:1;border:1px solid var(--line);border-radius:3px}
.charts .barrow{grid-template-columns:minmax(0,176px) minmax(0,1fr) 56px;gap:12px}
.shell .bars .stack{height:28px}
}

/* the storefront: its own surface, deliberately not the report's chrome */
.page{--sb:#fff;--ss:#f5f7fa;--sl:#e4e8ef;--si:#10131a;--si2:#586274;--si3:#8a93a4;--sa:#1b57bb;--sg:rgba(27,87,187,.10);
flex:1;min-height:0;overflow:auto;background:var(--sb);color:var(--si);border:1px solid var(--line);border-radius:0 0 3px 3px;scroll-behavior:smooth}
:root[data-theme=dark] .page{--sb:#0c0f14;--ss:#151a22;--sl:#232a36;--si:#f4f6fa;--si2:#a6b0c0;--si3:#6e798b;--sa:#80b4ff;--sg:rgba(128,180,255,.13)}
.pdp{display:grid;grid-template-columns:minmax(0,5fr) minmax(0,6fr);gap:36px;align-items:center;padding:36px 36px 12px;
background:radial-gradient(700px 320px at 88% -8%,var(--sg),transparent 70%)}
.gallery{display:flex;align-items:center;justify-content:center;aspect-ratio:1/1;padding:22px;border-radius:3px;overflow:hidden;
background:radial-gradient(circle at 50% 28%,#fff 0,#e9edf4 78%);box-shadow:0 30px 70px -30px rgba(0,0,0,.55),0 0 0 1px rgba(255,255,255,.06)}
.gallery img{display:block;width:100%;height:100%;object-fit:contain;mix-blend-mode:multiply}
.noimg{color:#6b7587;font-size:13px;padding:16px;text-align:center}
.pinfo{min-width:0}
.pinfo h2{margin:0;font-size:clamp(30px,4.2cqi,46px);line-height:1.05;font-weight:700;letter-spacing:-.03em}
.pinfo .src{display:inline-block;margin:10px 0 0;padding:3px 10px;border-radius:3px;background:var(--sg);color:var(--sa);font-size:12px;font-weight:600}
.badges{display:flex;flex-wrap:wrap;gap:6px;margin-top:16px}
.badges .chip{border:1px solid var(--sl);background:var(--ss);color:var(--si2);padding:4px 11px;border-radius:3px;font-size:12px}
.pinfo h3.hh{margin:26px 0 10px;font-size:11px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:var(--si3)}
.hltiles{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.hltile{position:relative;background:var(--ss);border:1px solid var(--sl);border-radius:3px;padding:16px 16px 14px;min-width:0}
.hltile::before{content:"";position:absolute;left:16px;top:-1px;width:26px;height:3px;border-radius:0 0 3px 3px;background:var(--sa)}
.hlk{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:var(--si3);margin-bottom:5px;font-weight:600}
.hlv{display:flex;flex-direction:column;gap:4px;align-items:flex-start;font-size:16px;font-weight:650;line-height:1.3}
.hlv .none{font-size:14px}
#ppbody{padding:0 36px 40px}
.sec{margin-top:36px;padding-top:30px;border-top:1px solid var(--sl)}
.sec>h3{margin:0 0 20px;font-size:24px;font-weight:700;letter-spacing:-.02em}
.feats{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:24px 36px}
.feat h4{margin:0 0 8px;font-size:13px;color:var(--sa);letter-spacing:.02em}
.flist{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:7px;font-size:14px;color:var(--si)}
.flist li{padding-left:16px;position:relative}
.flist li::before{content:"";position:absolute;left:0;top:.62em;width:6px;height:6px;border-radius:3px;background:var(--sa);opacity:.7}
h4.cat{display:flex;align-items:center;gap:10px;margin:30px 0 12px;font-size:11px;font-weight:700;color:var(--si3);letter-spacing:.12em;text-transform:uppercase}
h4.cat::after{content:"";flex:1;height:1px;background:var(--sl)}
.sec>h3+h4.cat{margin-top:0}
.specgrid{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px;align-items:start}
.spec{background:var(--ss);border:1px solid var(--sl);border-radius:3px;padding:14px 0 6px;min-width:0;overflow:hidden}
.spec h5{margin:0 0 6px;padding:0 16px;font-size:14px;font-weight:700}
.row{display:grid;grid-template-columns:minmax(0,min(220px,32%)) minmax(0,1fr);gap:12px;padding:9px 16px;font-size:13px;border-top:1px solid var(--sl);text-align:left}
.k{color:var(--si2);font-weight:500;cursor:help;overflow-wrap:anywhere}
.v{display:flex;flex-direction:column;gap:4px;align-items:flex-start;min-width:0;color:var(--si);font-weight:550}
.chip{display:inline-block;overflow-wrap:anywhere;border-radius:3px}
.chip small{display:block;font-size:11px;font-weight:400;opacity:.85}
.none{color:var(--si3);font-weight:400}
.page .chip.ok{background:var(--okbg);color:var(--okink);padding:2px 8px}
.page .chip.mis{background:var(--misbg);color:var(--misink);padding:2px 8px;box-shadow:inset 0 0 0 1px var(--s4)}
.page .chip.extra{background:var(--exbg);color:var(--exink);padding:2px 8px;box-shadow:inset 0 0 0 1px #d9a526}
.page .chip.hole{background:transparent;color:var(--misink);padding:2px 8px;border:1px dashed var(--s4)}
@container (max-width:560px){
.pdp{grid-template-columns:1fr;gap:22px;padding:20px 18px 8px}.gallery{aspect-ratio:4/3}#ppbody{padding:0 18px 28px}
.row{grid-template-columns:1fr;gap:2px}.pinfo h2{font-size:30px}}
@container (max-width:440px){.hltiles{grid-template-columns:1fr}}
@media(max-width:720px){.hint{margin-left:0;width:100%}.ppframe{padding:8px}}

.theme{flex:none;margin-top:4px}
.pdp{background:none}
.gallery{border-radius:3px;box-shadow:none;border:1px solid var(--sl);background:#fff}
.hltile{background:none;border-radius:3px}
.page{overflow-x:hidden;border-radius:0 0 3px 3px}
#pp.full .pdp,#pp.full #ppbody{width:min(100%,1600px);margin-inline:auto}
@media(min-width:1000px){#pp.full .pdp{grid-template-columns:minmax(0,4fr) minmax(0,5fr);gap:clamp(24px,3vw,48px);padding:clamp(24px,3vw,44px) clamp(24px,3vw,48px) 16px}
#pp.full .gallery{aspect-ratio:4/3;max-height:70vh}}
.specgrid{display:block;columns:2 280px;column-gap:40px}
.spec{background:none;border:0;border-radius:0;padding:0;margin:0 0 26px;break-inside:avoid;overflow:visible}
.spec h5{padding:0 0 8px;margin:0;border-bottom:2px solid var(--si);font-size:13px}
.row{padding:8px 0}
.method{max-width:none;margin:44px 0 0;padding-top:32px;border-top:1px solid var(--line)}
.method .eyebrow{font-size:11px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:var(--ink3)}
.method h2{font-size:24px;margin:4px 0 10px}.method h3{font-size:15px;margin:0 0 6px}
.method p,.method li{color:var(--ink2);max-width:72ch}.method p{margin:0 0 8px}
.lead{font-size:16px;color:var(--ink)!important}
.steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));border:1px solid var(--line);margin:24px 0}
.step{padding:18px;border-right:1px solid var(--line);border-bottom:1px solid var(--line);margin:0 -1px -1px 0}
.step .n{font:600 12px ui-monospace,Menlo,monospace;color:var(--up)}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr));gap:28px;margin-top:8px}
pre.code{margin:8px 0 14px;padding:12px 14px;background:var(--track);border:1px solid var(--line);border-radius:3px;font:12px/1.55 ui-monospace,Menlo,Consolas,monospace;color:var(--ink);overflow-x:auto}
.trace{border:1px solid var(--line);margin:8px 0 14px}.trace>div{display:grid;grid-template-columns:minmax(0,190px) minmax(0,1fr);gap:12px;padding:8px 12px;font-size:13px;border-top:1px solid var(--line)}
.trace>div:first-child{border-top:0;background:var(--track)}.trace b{font-weight:600;color:var(--ink2)}.trace>div>*{min-width:0;overflow-wrap:anywhere}
.trace small,.ppt small{display:block;font-size:11px;font-weight:400}.mlink{color:var(--up)}
.trace .good{color:var(--okink);background:var(--okbg)}.trace .bad{color:var(--misink);background:var(--misbg)}
.step pre.code{white-space:pre-wrap;overflow-wrap:anywhere}
.method ul{margin:6px 0 14px;padding-left:18px}

.hero{border-top:3px solid var(--ink);padding-top:12px;margin-bottom:30px}
.hero-top{display:flex;justify-content:space-between;align-items:center;gap:12px}
.hero .eyebrow{font-size:11px;font-weight:700;letter-spacing:.14em;text-transform:uppercase;color:var(--ink3)}
.hero-body{display:grid;grid-template-columns:minmax(0,1fr) minmax(260px,340px);gap:28px 72px;align-items:start;margin-top:24px}
.hero h1{margin:22px 0 0;max-width:24ch;text-wrap:balance;font:600 clamp(32px,3.7vw,52px)/1.07 "Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;letter-spacing:-.02em}
.hero .lede{margin:0 0 12px;max-width:62ch;font-size:18px;line-height:1.6;color:var(--ink)}
.hero .more{margin:0 0 18px;max-width:62ch;font-size:15px;line-height:1.65;color:var(--ink2)}
.hero .go{font-size:14px;font-weight:600;color:var(--up);text-decoration:none;border-bottom:1px solid currentColor}
.noimg svg{display:block;margin:0 auto}

.decide{background:var(--card);border:1px solid var(--line);padding:16px 18px;font-size:13px;min-width:0}
.dh{display:flex;justify-content:space-between;align-items:baseline;gap:10px;flex-wrap:wrap}.dh b{font-size:14px}.dh span{color:var(--ink3);font-size:12px}
.dchips{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0}
.dchips button{font:inherit;font-size:12px;padding:4px 9px;border:1px solid var(--line);background:var(--card);color:var(--ink2);border-radius:3px;cursor:pointer}
.dchips button[aria-pressed=true]{background:var(--ink);color:var(--card);border-color:var(--ink)}
.din{background:var(--track);padding:8px 10px;margin-bottom:12px}.din small{display:block;font-size:10px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:var(--ink3)}
.din code{font:13px ui-monospace,Menlo,Consolas,monospace;color:var(--ink)}
.dq{margin-bottom:10px}.dqh{display:flex;justify-content:space-between;gap:10px;padding-bottom:4px;border-bottom:1px solid var(--ink)}.dqh b{font-size:12px}.dqh span{font-size:11px;color:var(--ink3)}
.dr{display:grid;grid-template-columns:minmax(0,150px) minmax(0,1fr) 64px 34px;gap:10px;align-items:center;padding:4px 4px;border-bottom:1px solid var(--line);font-size:12px}
.dr.win{background:var(--hl)}.dk{font:12px ui-monospace,Menlo,Consolas,monospace;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.dr.win .dk{font-weight:700}
.dd{color:var(--ink3);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.db{height:8px;background:var(--track)}.db i{display:block;height:100%;background:var(--ink3);opacity:.6}.dr.win .db i{background:var(--up);opacity:1}
.dp{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink2)}.dr.win .dp{color:var(--ink);font-weight:700}
.dmore{padding:4px;font-size:11px;color:var(--ink3)}
.dnote{margin:8px 0 4px;font-size:12px;color:var(--ink2)}.dcap{margin:0;font-size:11px;color:var(--ink3)}
@media(max-width:520px){.dr{grid-template-columns:minmax(0,1fr) 56px 32px}.dd{display:none}}
.decide{container-type:inline-size}
.dqs{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:22px}
.dr{grid-template-columns:minmax(0,1fr) 36px;grid-template-areas:"k p" "d d" "b b";gap:2px 8px;padding:8px 6px}
.dk{grid-area:k}.dp{grid-area:p}.dd{grid-area:d;display:block;font-size:11px}.db{grid-area:b;height:5px;margin-top:4px}
@container (max-width:600px){.dqs{grid-template-columns:1fr;gap:10px}}
.dqh b{white-space:nowrap}
@container (max-width:780px){.dqh span{display:none}}
"""

LAYOUT_CSS = """
/* ---- Layout layer: one width, one spacing scale, one prose style. Loaded last. ---- */
:root{--display:"Iowan Old Style","Palatino Linotype",Palatino,Georgia,serif;
--wrap:clamp(1240px,76vw,1760px);
--sp-2:16px;--sp-3:clamp(20px,1.5vw,28px);--sp-4:clamp(36px,3vw,52px);--sp-5:clamp(56px,5vw,88px);--sp-6:clamp(80px,7vw,120px);
--prose:16px;--measure:66ch}
@media(min-width:1800px){body{font-size:16px}}
main{max-width:var(--wrap);padding:0 clamp(32px,2.4vw,56px) var(--sp-6)}

/* hero */
.hero{border-top:3px solid var(--ink);padding-top:14px;margin-bottom:var(--sp-5)}
.hero-body{display:grid;grid-template-columns:minmax(0,7fr) minmax(0,5fr);gap:var(--sp-3) clamp(48px,5vw,96px);align-items:end;margin-top:var(--sp-3)}
.hero h1{grid-column:1/-1;margin:0;max-width:24ch;font:600 clamp(34px,3.8vw,68px)/1.04 var(--display);letter-spacing:-.02em;text-wrap:balance}
.hero-copy{padding:0;min-width:0}
.hero .lede{margin:0 0 var(--sp-2);max-width:var(--measure);font-size:clamp(17px,1.1vw,20px);line-height:1.6}

/* dashboard */
.shell{display:grid;gap:var(--sp-3);margin:0}
.shell .charts>.card,.trends>.card{margin:0}
.trends{margin-top:var(--sp-3)}
.trends .vgrid{grid-template-columns:repeat(auto-fill,minmax(250px,1fr))}
@media(min-width:1100px){.trends .vgrid{grid-template-columns:repeat(var(--cols,4),minmax(0,1fr))}}
@media(min-width:1180px){
.shell{grid-template-columns:minmax(460px,10fr) minmax(0,14fr);align-items:stretch}
.shell .charts{display:flex;flex-direction:column}
.shell .charts>.card{flex:1;display:flex;flex-direction:column}
.bars{flex:1;display:flex;flex-direction:column;justify-content:space-between}
#pp{contain:size;min-height:760px;max-height:none}
}

/* method */
.method{max-width:none;margin:var(--sp-6) 0 0;padding-top:var(--sp-4);border-top:1px solid var(--ink)}
.mtop{display:block}
.method h2{margin:6px 0 0;max-width:28ch;font:600 clamp(28px,2.8vw,52px)/1.08 var(--display);letter-spacing:-.02em;text-wrap:balance}
.toc{margin:var(--sp-4) 0 0}
.msec{margin-top:var(--sp-5);padding-top:var(--sp-4);border-top:1px solid var(--line)}
.toc+.msec{margin-top:var(--sp-5);padding-top:0;border-top:0}
.mhead{margin-bottom:var(--sp-3)}
.method .mhead h3{font:600 clamp(24px,2vw,32px)/1.15 var(--display);letter-spacing:-.01em}

/* prose: one size, one colour, one measure */
.method p,.method li{font-size:var(--prose);line-height:1.65;color:var(--ink2);max-width:var(--measure)}
.method .fcard p{font-size:14.5px;max-width:none}
.method .wbody p{font-size:15.5px}
.method .decide p{font-size:12px;max-width:none}.method .decide .dcap{font-size:11px;color:var(--ink3)}
.taxonomy-intro{max-width:none;margin:var(--sp-3) 0 0;display:block}
.method .taxonomy-intro p{margin:0 0 12px;max-width:none}
.walk{max-width:none;margin:0}
.wstep{padding:16px 0}
.method .wcap{margin:var(--sp-3) 0 0;text-align:justify}
.method .pintro{margin:0 0 var(--sp-4)}
.method .mnote{margin:0 0 var(--sp-2)}.method .mnote.after{margin:var(--sp-2) 0 0}
.codestack{display:grid;gap:var(--sp-2);min-width:0}
.cblock{border:1px solid var(--line);background:var(--card);padding:14px 16px;min-width:0}
.cblock .fk{margin-bottom:8px}.cblock pre.code{margin:0;white-space:pre-wrap;overflow-wrap:anywhere;font-size:12.5px}
.codestack>.mnote{margin:0}
.mcard{border:1px solid var(--line);background:var(--card);padding:clamp(20px,1.6vw,30px);border-radius:3px;min-width:0}
.mcard h4.sub{margin:0 0 12px}
.split+.split{margin-top:var(--sp-3)}
@media(min-width:1000px){
.split.rules{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:var(--sp-3) var(--sp-5)}
.split.flow{grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:var(--sp-3) var(--sp-5)}
.split.tune{grid-template-columns:1fr 1fr;gap:var(--sp-3);margin-top:var(--sp-5);align-items:stretch}
.recipe.flowrow{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:0 28px;max-width:none;margin:0}
.flowrow>li{padding:52px 0 0}
.flowrow>li::before{top:0}
.flowrow>li:not(:last-child)::after{left:44px;right:-16px;top:16px;bottom:auto;width:auto;height:1px}
}
@media(max-width:720px){.taxonomy-intro{grid-template-columns:1fr;gap:12px}}
@media(max-width:1000px){.hero-body{grid-template-columns:1fr;gap:var(--sp-3)}.mcard+.mcard{margin-top:var(--sp-3)}.taxonomy-intro p{padding:0}}
@media(max-width:720px){.fk{flex-wrap:wrap}main{padding:0 16px 56px}.method{margin-top:56px}}
"""

PAGE_JS = r"""
(function(){
const DATA=JSON.parse(document.getElementById('data').textContent);
const dlg=document.getElementById('pp'),$=id=>document.getElementById(id);
const E=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
$('pppage').innerHTML='<div class="pdp"><div class="gallery" id="ppgal"></div><div class="pinfo" id="ppinfo"></div></div><div id="ppbody"></div>';
const PH='<svg viewBox="0 0 240 200" role="img" aria-label="Illustration of a desktop PC" style="width:80%;height:auto"><g fill="none" stroke="#8a93a4" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"><rect x="72" y="18" width="150" height="98" rx="3"/><path d="M147 116v22M122 140h50"/><rect x="14" y="52" width="42" height="112" rx="3"/><path d="M25 72h20M25 82h20"/><circle cx="35" cy="148" r="4"/><rect x="68" y="160" width="130" height="16" rx="3"/></g><rect x="80" y="26" width="134" height="82" fill="#e6eaf1"/></svg>';
(function(){const g=$('ppgal');
if(!DATA.image){g.innerHTML='<span class="noimg">'+PH+'</span>';return;}
const im=new Image();im.alt='Product photo';im.referrerPolicy='no-referrer';
im.addEventListener('error',()=>{g.innerHTML='<span class="noimg">'+PH+'</span>';});
im.src=DATA.image;g.appendChild(im);})();
const WORDS={cpu:'CPU',usb:'USB',ram:'RAM',wifi:'Wi-Fi',dpi:'DPI',os:'OS',rgb:'RGB',hdmi:'HDMI',gpu:'GPU',uefi:'UEFI',bios:'BIOS'};
const TITLES={display_graphics:'Graphics & display',power_cooling:'Power & cooling',drivers_firmware:'Drivers & firmware',
applications_permissions:'Applications & permissions',maintenance_safety:'Maintenance & safety',performance_compatibility:'Performance & compatibility',
general_reference:'General reference',peripheral_connections:'Peripheral connections',input_devices:'Input devices',audio_devices:'Audio devices',
operating_system:'Operating system',wired_networking:'Wired networking',wireless_networking:'Wireless networking',upgrade_planning:'Upgrade planning'};
function human(k){if(TITLES[k])return TITLES[k];const w=k.split('_').map(x=>WORDS[x]||x);if(!WORDS[k.split('_')[0]])w[0]=w[0].charAt(0).toUpperCase()+w[0].slice(1);return w.join(' ');}
const byLabel={},known=new Set();
DATA.tax.forEach(c=>c.subs.forEach(s=>s.labels.forEach(l=>{const p=c.key+'/'+s.key+'/'+l.key;byLabel[l.key]=p;known.add(p);})));
const HERO=[['Processor','cpu_model',['cpu_core_count','cpu_thread_count','cpu_max_boost_frequency']],
['Graphics','graphics_card_model',['graphics_memory_capacity']],
['Memory','system_memory_capacity',['memory_data_rate','memory_module_configuration']],
['Storage','storage_device_capacity',['storage_read_speed','storage_interface']],
['Display','monitor_diagonal',['monitor_resolution','monitor_refresh_rate','monitor_panel_type']],
['Connectivity','wifi_standard',['ethernet_port_speed','bluetooth_version']]];
const st={model:null,version:null,marked:false};
const wide=matchMedia('(min-width:1180px)');
const th=document.getElementById('theme'),root=document.documentElement;
function setTheme(t){root.dataset.theme=t;th.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.t===t)));}
th.addEventListener('click',e=>{const b=e.target.closest('[data-t]');if(b)setTheme(b.dataset.t);});setTheme('light');
function fieldName(p){const a=p.split('/');return a.length===3?human(a[2])+' ('+human(a[1])+')':p;}
function analyze(run){
const refPath={},placed={};
Object.entries(DATA.ref).forEach(([p,fs])=>fs.forEach(f=>{refPath[f]=p;}));
Object.entries(run).forEach(([p,fs])=>fs.forEach(f=>{placed[f]=p;}));
let ok=0,mis=0,miss=0,extra=0;const facts=Object.keys(refPath);
facts.forEach(f=>{if(placed[f]===refPath[f])ok++;else if(placed[f])mis++;else miss++;});
Object.keys(placed).forEach(f=>{if(!refPath[f])extra++;});
let fields=0,fieldsOk=0;
new Set([...Object.keys(DATA.ref),...Object.keys(run)]).forEach(p=>{
const a=[...(DATA.ref[p]||[])].sort().join('|'),b=[...(run[p]||[])].sort().join('|');fields++;if(a===b)fieldsOk++;});
return {refPath,placed,ok,mis,miss,extra,total:facts.length,fields,fieldsOk};
}
function render(){
const run=DATA.runs[st.model][st.version],A=analyze(run);
const tmpl=p=>(DATA.ref[p]||[]).length>0||(run[p]||[]).length>0;
function chips(p){
const shown=run[p]||[],exp=DATA.ref[p]||[],out=[];
shown.forEach(f=>{const rp=A.refPath[f];
if(!st.marked)out.push('<span class="chip">'+E(f)+'</span>');
else if(rp===p)out.push('<span class="chip ok">'+E(f)+'</span>');
else if(rp)out.push('<span class="chip mis">'+E(f)+'<small>belongs in: '+E(fieldName(rp))+'</small></span>');
else out.push('<span class="chip extra">'+E(f)+'<small>not in the reference</small></span>');});
if(st.marked)exp.forEach(f=>{if(!shown.includes(f)){const w=A.placed[f];
out.push('<span class="chip hole">expected: '+E(f)+'<small>'+(w?'placed under '+E(fieldName(w)):'not returned')+'</small></span>');}});
return out;}
const cell=(p,none)=>{const c=chips(p);return c.length?c.join(''):(none||'');};
const none='<span class="none">Not specified</span>';
const badges=['product_warranty_term','operating_system_name'].map(k=>byLabel[k]).filter(Boolean).flatMap(chips).join('');
let tiles='',feats='';
HERO.forEach(([title,main,subs])=>{if(!byLabel[main])return;
tiles+='<div class="hltile"><div class="hlk">'+E(title)+'</div><div class="hlv">'+cell(byLabel[main],none)+'</div></div>';
const items=subs.map(k=>byLabel[k]).filter(Boolean).flatMap(chips).map(c=>'<li>'+c+'</li>').join('');
if(items)feats+='<div class="feat"><h4>'+E(title)+'</h4><ul class="flist">'+items+'</ul></div>';});
let specs='';
DATA.tax.forEach(c=>{let cards='';
c.subs.forEach(s=>{const rows=s.labels.filter(l=>tmpl(c.key+'/'+s.key+'/'+l.key)).map(l=>{const p=c.key+'/'+s.key+'/'+l.key;
return '<div class="row"><span class="k" title="'+E(l.desc)+'">'+E(human(l.key))+'</span><span class="v">'+cell(p,none)+'</span></div>';}).join('');
if(rows)cards+='<section class="spec"><h5>'+E(human(s.key))+'</h5>'+rows+'</section>';});
if(cards)specs+='<h4 class="cat">'+E(human(c.key))+'</h4><div class="specgrid">'+cards+'</div>';});
const stray=Object.keys(run).filter(p=>!known.has(p));
if(stray.length)specs+='<h4 class="cat">Unrecognized fields</h4><div class="specgrid"><section class="spec">'+
stray.map(p=>'<div class="row"><span class="k">'+E(p)+'</span><span class="v">'+cell(p)+'</span></div>').join('')+'</section></div>';
$('ppinfo').innerHTML='<h2>Desktop PC</h2><p class="src">Hydrated from '+E(DATA.info[st.model].name)+' · v'+E(st.version)+'</p>'+
(badges?'<div class="badges">'+badges+'</div>':'')+
(tiles?'<h3 class="hh">Highlights</h3><div class="hltiles">'+tiles+'</div>':'');
$('ppbody').innerHTML=(feats?'<section class="sec"><h3>Features</h3><div class="feats">'+feats+'</div></section>':'')+
(specs?'<section class="sec"><h3>Specifications</h3>'+specs+'</section>':'');
const info=DATA.info[st.model];
$('ppname').innerHTML=E(info.name)+' <small>'+[info.maker,info.detail].filter(Boolean).map(E).concat(info.links.map(l=>'<a class="mlink" href="'+E(l[1])+'" target="_blank" rel="noopener">'+E(l[0])+'</a>')).join(' \u00b7 ')+'</small>';
const sc=DATA.scores[st.model]&&DATA.scores[st.model][st.version];
$('ppscore').textContent=sc==null?'':sc.toFixed(1)+'% weighted score';
$('ppsum').innerHTML='<span class="sm good">'+A.ok+' of '+A.total+' facts in the right field</span>'+
(A.mis?'<span class="sm bad">'+A.mis+' in the wrong field</span>':'')+(A.miss?'<span class="sm bad">'+A.miss+' not returned</span>':'')+
(A.extra?'<span class="sm warn">'+A.extra+' not in the reference</span>':'')+'<span class="sm">'+A.fieldsOk+' of '+A.fields+' fields exactly right</span>';
const vs=Object.keys(DATA.runs[st.model]).sort((a,b)=>a-b);
$('ppver').innerHTML=vs.map(v=>'<button type="button" data-v="'+E(v)+'" aria-pressed="'+(v===st.version)+'">v'+E(v)+'</button>').join('');
dlg.querySelectorAll('[data-mode]').forEach(b=>b.setAttribute('aria-pressed',String((b.dataset.mode==='1')===st.marked)));
}
function open(model,version){
const runs=DATA.runs[model];if(!runs)return;
const vs=Object.keys(runs).sort((a,b)=>a-b);
st.model=model;st.version=version&&runs[version]?version:(runs[DATA.latest]?DATA.latest:vs[vs.length-1]);
render();
const tip=document.getElementById('tip');if(tip)tip.hidden=true;
dlg.classList.add('open');$('pprestore').hidden=true;$('pppage').scrollTop=0;syncSel();
dlg.setAttribute('aria-modal',String(!wide.matches));
if(!wide.matches)document.documentElement.classList.add('lock');
}
function activate(e){
const host=e.target.closest('[data-model]');if(!host||dlg.contains(e.target)||e.target.closest('a'))return;
const pt=e.target.closest('.pt');open(host.dataset.model,pt?pt.dataset.version:null);
if(wide.matches){const r=dlg.getBoundingClientRect();if(r.bottom<80||r.top>innerHeight-80)dlg.scrollIntoView({behavior:'smooth',block:'center'});}
}
document.addEventListener('click',activate);
document.addEventListener('keydown',e=>{
if(e.key!=='Enter'&&e.key!==' ')return;
const host=e.target.closest&&e.target.closest('[data-model]');
if(host&&!dlg.contains(e.target)&&(e.target===host||e.target.closest('.pt,.seg,.score'))){e.preventDefault();activate(e);}});
dlg.addEventListener('click',e=>{
const v=e.target.closest('[data-v]');if(v){st.version=v.dataset.v;render();return;}
const m=e.target.closest('[data-mode]');if(m){st.marked=m.dataset.mode==='1';render();}});
function syncSel(){const on=dlg.classList.contains('open');
document.querySelectorAll('[data-model]').forEach(h=>{if(!dlg.contains(h))h.classList.toggle('sel',on&&h.dataset.model===st.model);});}
function closeIt(){setFull(false);dlg.classList.remove('open');$('pprestore').hidden=!st.model;document.documentElement.classList.remove('lock');syncSel();}
$('ppclose').addEventListener('click',closeIt);
function setFull(on){dlg.classList.toggle('full',on);dlg.setAttribute('aria-modal',String(on));document.documentElement.classList.toggle('lock',on);
const b=$('ppfull'),t=on?'Exit full screen':'Full screen';b.setAttribute('aria-label',t);b.title=t;}
$('ppfull').addEventListener('click',()=>setFull(!dlg.classList.contains('full')));
$('pprestore').addEventListener('click',()=>{if(st.model)open(st.model,st.version);});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&dlg.classList.contains('full'))setFull(false);else if(e.key==='Escape'&&!wide.matches)closeIt();});
wide.addEventListener('change',()=>{if(!wide.matches)closeIt();else if(!dlg.classList.contains('open'))open(DATA.top);});
if(wide.matches&&DATA.top)open(DATA.top);

(function(){const host=$('decide');if(!host)return;
const FACTS=['2.5 Gb/s Ethernet port','IPS monitor panel','Motherboard includes UEFI firmware','PCI Express 4.0 x4 storage interface'];
const fp={};Object.entries(DATA.ref).forEach(([p,fs])=>fs.forEach(f=>{fp[f]=p;}));
const facts=FACTS.filter(f=>fp[f]);if(!facts.length){host.hidden=true;return;}
const models=Object.keys(DATA.runs).filter(m=>DATA.runs[m][DATA.latest]);let cur=facts[0];
const clip=(t,n)=>t.length>n?t.slice(0,n-1)+'\u2026':t;
function tally(a){const c={};a.forEach(x=>{if(x)c[x]=(c[x]||0)+1;});return Object.entries(c).sort((a,b)=>b[1]-a[1]);}
function where(m,f){const run=DATA.runs[m][DATA.latest];for(const p in run){if(run[p].includes(f))return p;}return null;}
function probs(opts,win,run){const rest=opts.filter(o=>o!==win);if(run&&rest.includes(run)){rest.splice(rest.indexOf(run),1);rest.unshift(run);}
const w=[.12,.04,.02,.01,.01],raw=rest.map((_,i)=>w[Math.min(i,4)]),sum=raw.reduce((a,b)=>a+b,0)||1,pw=rest.length?.82:1;
return [[win,pw]].concat(rest.map((o,i)=>[o,(1-pw)*raw[i]/sum]));}
function block(n,title,ask,opts,win,run,desc){const rows=probs(opts,win,run),shown=rows.slice(0,3),hid=rows.length-shown.length;
return '<div class="dq"><div class="dqh"><b>'+n+' \u00b7 '+title+'</b><span>'+ask+'</span></div>'+
shown.map(r=>'<div class="dr'+(r[0]===win?' win':'')+'" title="'+E(desc[r[0]]||'')+'"><span class="dk">'+E(r[0])+'</span><span class="dd">'+E(clip(desc[r[0]]||'',64))+
'</span><span class="db"><i style="width:'+Math.max(2,Math.round(r[1]*100))+'%"></i></span><span class="dp">'+Math.round(r[1]*100)+'%</span></div>').join('')+
(hid?'<div class="dmore">+ '+hid+' more option'+(hid>1?'s':'')+', each scored too</div>':'')+'</div>';}
function draw(){const parts=fp[cur].split('/'),cat=DATA.tax.find(x=>x.key===parts[0]),sub=cat.subs.find(x=>x.key===parts[1]);
const wr=models.map(m=>where(m,cur)).filter(p=>p!==fp[cur]);
const runner=i=>{const t=tally(wr.filter(p=>p&&p.split('/').slice(0,i).join('/')===parts.slice(0,i).join('/')&&p.split('/')[i]!==parts[i]).map(p=>p.split('/')[i]));return t.length?t[0][0]:null;};
const dmap=a=>Object.fromEntries(a.map(x=>[x.key,x.desc||'']));
const top=tally(wr)[0];
const note=wr.length?wr.length+' of '+models.length+' models filed this one elsewhere'+(top?', most often under '+E(top[0].split('/').join(' / ')):'')+'.':'Every model filed this one correctly.';
host.innerHTML='<div class="dh"><b>Illustrative model decisions</b></div>'+
'<div class="dchips">'+facts.map(f=>'<button type="button" aria-pressed="'+(f===cur)+'" data-f="'+E(f)+'">'+E(clip(f,30))+'</button>').join('')+'</div>'+
'<div class="din"><small>Input text</small><code>'+E(cur)+'</code></div>'+
'<div class="dqs">'+block(1,'Category','Which category best fits the fact?',DATA.tax.map(x=>x.key),parts[0],runner(0),dmap(DATA.tax))+
block(2,'Subcategory','Within '+E(parts[0])+'',cat.subs.map(x=>x.key),parts[1],runner(1),dmap(cat.subs))+
block(3,'Label','Within '+E(parts[1])+'',sub.labels.map(x=>x.key),parts[2],runner(2),dmap(sub.labels))+'</div>'+
'<p class="dnote">'+note+'</p><p class="dcap">Bars illustrate the returned probabilities. The model assigns a probability to every option; the benchmark retains the highest-scoring option at each level.</p>';}
host.addEventListener('click',e=>{const b=e.target.closest('[data-f]');if(b){cur=b.dataset.f;draw();}});
draw();})();

})();
"""


def grid_cols(n: int) -> int:
    """Column count (3-5) that leaves the last row of n cards as full as possible."""
    return max(range(3, 6), key=lambda c: (n % c == 0, (n % c or c) / c, c))


def render_intro() -> str:
    return (
        '<header class="hero"><div class="hero-top">'
        f'<span class="eyebrow">Data Organization Benchmark &middot; System One decision models</span>'
        '<div class="seg2 theme" id="theme"><button type="button" data-t="light">Light</button><button type="button" data-t="dark">Dark</button></div></div>'
        '<div class="hero-body">'
        '<h1>How well do decision models organize unstructured data?</h1><div class="hero-copy">'
        '<p class="lede">Information extracted from the web is rarely standardized, even when it describes familiar attributes such as processor names, graphics-card models, or CPU cache types. '
        'If a decision model can assign these details to a defined schema, the source text itself may be sufficient input. This benchmark measures how reliably models perform that classification.</p>'
        '<a class="go" href="#method">Read how the test works &darr;</a></div></div></header>')


def miss_trace(runs: dict, ref: dict, version: Any, fact: str = "2.5 Gb/s Ethernet port") -> tuple[str, str]:
    """Rows + sentence describing which models misfiled `fact`, from the real results."""
    want = next((p for p, fs in ref.items() if fact in fs), None)
    if not want:
        return "", ""
    rows = [f'<div><b></b><b>{esc(fact)}</b></div>', f'<div class="good"><b>Reference</b><span>{esc(want.replace("/", " / "))}</span></div>']
    wrong = total = 0
    for model in sorted(runs):
        run = runs[model].get(str(version))
        if run is None:
            continue
        total += 1
        at = next((p for p, fs in run.items() if fact in fs), None)
        if at != want:
            wrong += 1
            rows.append(f'<div class="bad"><b>{esc(display(model))}<small>{model_links(model)}</small></b><span>{esc((at or "not returned").replace("/", " / "))}</span></div>')
    return '<div class="trace">' + "".join(rows) + '</div>', f"{wrong} of {total} models misfiled this one fact."


# ---- BEGIN NEW METHOD SECTION ----
FILE_ORDER = ("facts", "taxonomy", "truth")


def file_meta(files: dict[str, dict[str, Any]], key: str) -> str:
    f = files.get(key)
    if not f:
        return ""
    size = len(f["text"].encode("utf-8"))
    size_txt = f"{size / 1024:.1f} KB" if size >= 1024 else f"{size} bytes"
    return f'{len(f["text"].splitlines())} lines &middot; {size_txt}'


def expand_button(files: dict[str, dict[str, Any]], key: str, label: str = "Expand file") -> str:
    if key not in files:
        return ""
    return (f'<button type="button" class="expand" data-file="{key}">'
            '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M9.5 2H14v4.5M6.5 14H2V9.5M14 2 9 7M2 14l5-5" '
            'fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>'
            f'{label}</button>')


def render_method(tax: list[dict[str, Any]], n_facts: int, runs: dict | None = None, ref: dict | None = None,
                  version: Any = "", files: dict[str, dict[str, Any]] | None = None) -> str:
    files = files or {}
    n_cat = len(tax); n_sub = sum(len(c["subs"]) for c in tax)
    n_lab = sum(len(sub["labels"]) for c in tax for sub in c["subs"])
    html = """<section class="method" id="method">
<div class="mtop"><div class="eyebrow">Method</div>
<h2>How the test works</h2></div>
<nav class="toc" aria-label="Method sections">
<a href="#m-adapt"><span>1</span>Process overview</a><a href="#m-files"><span>2</span>Defining the taxonomy</a><a href="#m-rules"><span>3</span>Writing the rules</a><a href="#m-flow"><span>4</span>Fit data to your schema</a><a href="#m-code"><span>5</span>Transforming data in Python</a></nav>

<div class="msec" id="m-adapt">
<div class="mhead"><span class="mnum">1</span><h3>Process overview</h3></div>
<p class="pintro">The pipeline needs three things: unstructured data, a taxonomy and an answer key. Identify the categories, the subcategories within each category (as many as needed), and the labels within each subcategory. Write descriptions that explain what belongs in each place and distinguish similar choices.</p>
<ol class="recipe flowrow"><li><h4>Prepare your data</h4><p>Provide unstructured facts in a consistent format. Each item should express one self-contained idea that can be assigned to a field.</p></li><li><h4>Define your taxonomy</h4><p>Identify the categories, subcategories within each category, and labels within each subcategory. Add descriptions that clarify what belongs in each place and distinguish similar choices. People define this structure; the model applies it to the data.</p></li><li><h4>Create an answer key</h4><p>Label representative examples using the same nested structure. These ground-truth examples let you compare expected placements with pipeline results.</p></li><li><h4>Run the pipeline</h4><p>Give the unstructured data and taxonomy to a decision model. It selects a category, subcategory and label for each fact.</p></li><li><h4>Compare and refine</h4><p>Compare the ground-truth examples with the pipeline results. Use disagreements to refine the descriptions in your schema, then run the process again.</p></li></ol>

</div>

<div class="msec" id="m-files">
<div class="mhead"><span class="mnum">2</span><h3>Defining the taxonomy</h3></div>
<div class="fcards">
<article class="fcard"><div class="fk"><span class="ftag in">Input</span><span class="fm">__M_facts__</span></div>
<h4>Unstructured facts</h4>
<p>__F__ one-line statements about a desktop PC, shuffled and presented without field names. This represents common source material such as scraped product descriptions, support notes, or pasted specifications.</p>
<pre class="code">[
  "2.5 Gb/s Ethernet port",
  "IPS monitor panel",
  "Motherboard includes UEFI firmware",
  &hellip;
]</pre>__B_facts__</article>
<article class="fcard"><div class="fk"><span class="ftag sc">Schema</span><span class="fm">__M_taxonomy__</span></div>
<h4>The taxonomy</h4>
<p>Given unstructured facts and a hand-labeled answer key, the model fills this schema: __C__ categories, __S__ subcategories and __L__ labels. Each level has a plain-English description; the model uses them to file every fact.</p>
<pre class="code">"connectivity": {
  "description": "Network links and&hellip;",
  "subcategories": {
    "wired_networking": {
      "description": "Ethernet and other&hellip;",
      "labels": {
        "ethernet_port_speed": "Link speed of a&hellip;"</pre>__B_taxonomy__</article>
<article class="fcard"><div class="fk"><span class="ftag gt">Answer key</span><span class="fm">__M_truth__</span></div>
<h4>The ground truth</h4>
<p>The same facts, filed by hand into the taxonomy&rsquo;s shape. A model&rsquo;s output is graded by comparing its filing with this one, fact by fact. Models never see it.</p>
<pre class="code">"connectivity": {
  "wired_networking": {
    "ethernet_port_speed": [
      "2.5 Gb/s Ethernet port"
    ],
    "other_wired_networking": []
  }, &hellip;</pre>__B_truth__</article>
</div>
</div>

<div class="msec" id="m-rules">
<div class="mhead"><span class="mnum">3</span><h3>Writing the rules</h3></div>
<div class="split rules"><div>
<ol class="recipe">
<li><h4>Think in questions, not folders</h4><p>Every level of the taxonomy becomes one multiple-choice question: which category, then which subcategory, then which label. Each question needs between 2 and 26 options, and 4 to 8 is the comfortable range.</p></li>
<li><h4>Make options mutually exclusive</h4><p>If a fact could honestly go in two places, the model will split between them. Move one option, or merge the two.</p></li>
<li><h4>Say what belongs, and what does not</h4><p>A description is the rule the model reads. State what goes in, then name the nearest lookalike and where that one goes instead.</p></li>
<li><h4>Name keys so they read as answers</h4><p>The key is exactly what the model returns, so use specific snake_case names like <code>ethernet_port_speed</code>, not <code>speed</code>.</p></li>
<li><h4>End every subcategory with an &ldquo;other&rdquo;</h4><p>Every fact has to be filed somewhere. A catch-all keeps an odd fact from being forced into a wrong label.</p></li>
<li><h4>Classify, never extract</h4><p>Labels say where a fact goes, not what it says. The fact&rsquo;s text is stored unchanged, so a label like <code>ethernet_port_speed</code> holds the whole sentence, not the number.</p></li>
</ol></div>
<div class="codestack">
<div class="cblock"><div class="fk"><span class="ftag">Weak</span><span class="fm">vague, overlapping, no boundaries</span></div>
<pre class="code">"wired_networking": {
  "description": "Wired stuff",
  "labels": {
    "speed": "Speed",
    "ports": "Ports"
  }
}</pre></div>
<div class="cblock"><div class="fk"><span class="ftag in">Stronger</span><span class="fm">scoped, specific, with a catch-all</span></div>
<pre class="code">"wired_networking": {
  "description": "Cabled links. Wi-Fi is wireless_networking.",
  "labels": {
    "ethernet_port_speed": "Link speed of an Ethernet port.",
    "other_wired_networking": "Other cabled facts: ports, cables."
  }
}</pre></div>
<p class="mnote after">The stronger version tells the model where Wi-Fi goes, gives each label a clear job, and leaves room for facts that fit neither label. The code enforces the 2 to 26 option limits before it asks the model anything, so a malformed taxonomy fails fast.</p>
</div></div>
</div>

<div class="msec" id="m-flow">
<div class="mhead"><span class="mnum">4</span><h3>Fit data to your schema</h3></div>
<div class="split flow"><div class="sl"><p class="mnote">Rather than asking the model to write out a whole record, the pipeline asks three short multiple-choice questions in a row. Each answer narrows the options for the next, so the model never faces more than a handful of choices at once.</p><div class="walk">
<div class="wstep"><div class="wn">Q1</div><div class="wbody"><h4>Which category?</h4><p>Options: every top-level key (<code>hardware</code>, <code>connectivity</code>, <code>software</code>, <code>operations</code>) with its description.</p><p class="pick">Best answer for &ldquo;2.5 Gb/s Ethernet port&rdquo;: <code>connectivity</code></p></div></div>
<div class="wstep"><div class="wn">Q2</div><div class="wbody"><h4>Which subcategory, inside that category?</h4><p>Options: only the subcategories of <code>connectivity</code>: <code>wired_networking</code>, <code>wireless_networking</code>, <code>peripheral_connections</code>.</p><p class="pick">Best answer: <code>wired_networking</code></p></div></div>
<div class="wstep"><div class="wn">Q3</div><div class="wbody"><h4>Which label, inside that subcategory?</h4><p>Options: only the labels of <code>wired_networking</code>: <code>ethernet_port_speed</code>, <code>other_wired_networking</code>.</p><p class="pick">Best answer: <code>ethernet_port_speed</code></p></div></div>
</div>
<p class="mnote after">Every question returns a probability for each option, and the pipeline keeps the highest. Try other sample facts in the panel beside this list to watch the same three questions play out.</p></div><div class="sr"><div class="decide" id="decide" aria-label="Illustration of the decisions made for a sample fact"></div></div></div>
</div>
<div class="msec" id="m-code">
<div class="mhead"><span class="mnum">5</span><h3>Transforming data in Python</h3></div>
<div class="split rules"><div>
<ol class="recipe">
<li><h4>Write one question</h4><p>A <code>choice</code> question has instructions and a <code>criteria</code> object that maps each option key to its description. The question&rsquo;s name, here <code>category</code>, is where the answer will be found.</p></li>
<li><h4>Send a fact to the model</h4><p>Call <code>ollama.systemone</code> with a System One model, the fact as <code>state</code>, and your questions. Ollama must be running locally.</p></li>
<li><h4>Read the choice</h4><p>The answer for each named question has a <code>choice</code>, always one of your option keys, so there is nothing to parse or repair.</p></li>
<li><h4>File the fact and repeat</h4><p>Append the fact to the list for that key. Looping over every fact builds the structured dataset.</p></li>
</ol>
<p class="mnote after">For a deeper taxonomy, ask a second question whose options are only the chosen category&rsquo;s subcategories, exactly as in the walkthrough above.</p>
</div>
<div class="codestack">
<div class="cblock"><div class="fk"><span class="ftag">Python</span><span class="fm">three facts, one question</span></div>
<pre class="code">import ollama

facts = [
    "2.5 Gb/s Ethernet port",
    "IPS monitor panel",
    "Runs Windows 11",
]

questions = {
    "category": {
        "type": "choice",
        "instructions": "Pick the best category for this note.",
        "criteria": {
            "hardware": "Physical components and displays.",
            "connectivity": "Network links and ports.",
            "software": "Operating systems and programs.",
        },
    }
}

structured = {key: [] for key in questions["category"]["criteria"]}

for fact in facts:
    response = ollama.systemone(model="nimble", state=fact, questions=questions)
    choice = response.answers["category"].choice
    structured[choice].append(fact)

print(structured)</pre></div>
<div class="cblock"><div class="fk"><span class="ftag gt">Output</span><span class="fm">structured</span></div>
<pre class="code">{
  "hardware": ["IPS monitor panel"],
  "connectivity": ["2.5 Gb/s Ethernet port"],
  "software": ["Runs Windows 11"]
}</pre></div>
</div></div>
</div>
<div class="split tune"><div class="mcard"><h4 class="sub">Tuning the schema</h4>
<ul>
<li><b>A fact keeps landing in the wrong place?</b> Read the descriptions of the right and wrong options side by side. Add the rule that separates them to one or both.</li>
<li><b>Two labels you can never tell apart?</b> Merge them, or move one so they no longer share a parent.</li>
<li><b>Facts that fit nowhere?</b> Add an &ldquo;other&rdquo; label to that subcategory. An honest catch-all is better than a forced wrong answer.</li>
<li><b>Too many options?</b> Add a level. Questions with 4 to 8 options are much easier than ones with 26.</li>
</ul></div><div class="mcard"><h4 class="sub">Where else this fits</h4>
<p>The same pattern works anywhere messy text must land in known fields: support tickets, invoices and receipts, clinical or field notes, product catalogs, log triage. Decision models answer in one pass and return nothing that needs parsing or repair. They also expose a probability for every option, so low-confidence items can be routed to a person instead of being filed silently.</p></div></div>
</section>"""
    trace, note = miss_trace(runs or {}, ref or {}, version)
    html = html.replace("__MISS__", trace).replace("__MISSN__", note)
    for key in ("facts", "taxonomy", "truth"):
        html = (html.replace(f"__M_{key}__", file_meta(files, key))
                .replace(f"__B_{key}__", expand_button(files, key)))
    return html.replace("__F__", str(n_facts)).replace("__C__", str(n_cat)).replace("__S__", str(n_sub)).replace("__L__", str(n_lab))


FILE_DIALOG_HTML = """<dialog id="filedlg" aria-labelledby="fdname"><div class="fdbar">
<div class="fdt"><b id="fdname"></b><span id="fdmeta"></span></div>
<div class="fdctl"><button type="button" id="fdtreebtn" class="fdview" hidden>Schema view</button><button type="button" id="fdall" class="fdview" hidden>Collapse all</button><button type="button" id="fdcopy">Copy</button><button type="button" id="fddl">Download</button>
<button type="button" class="fdx" id="fdclose" aria-label="Close file">&times;</button></div></div>
<pre id="fdbody" tabindex="0"></pre><div id="fdtree" tabindex="0" aria-label="Collapsible schema categories"></div></dialog>"""

METHOD_CSS = """
:root{--syntax-key:#245ea8;--syntax-string:#39734c;--syntax-sub:#7952a0}
:root[data-theme=dark]{--syntax-key:#8bb9ff;--syntax-string:#a5d6a7;--syntax-sub:#c2a2ec}
.method{max-width:1480px;margin-left:auto;margin-right:auto}
.method .lead{font-size:18px;line-height:1.65;max-width:68ch}
.method h2{font-size:28px;line-height:1.15;margin:4px 0 10px;letter-spacing:-.02em}
.method p,.method li{line-height:1.6;font-size:15px}
.method code{font:13px ui-monospace,Menlo,Consolas,monospace;background:var(--track);padding:1px 5px;border-radius:3px;color:var(--ink)}
.method pre.code code{background:none;padding:0}
.toc{display:flex;flex-wrap:wrap;gap:8px 20px;margin:16px 0 4px;padding:9px 0;border-top:1px solid var(--line);border-bottom:1px solid var(--line)}
.toc a{display:flex;gap:8px;align-items:baseline;font-size:14px;color:var(--ink2);text-decoration:none}
.toc a span{font:600 11px ui-monospace,Menlo,monospace;color:var(--up)}.toc a:hover{color:var(--ink)}
.msec{margin-top:30px;scroll-margin-top:20px}
.split{margin:0}.split+.split{margin-top:14px}.split>div{min-width:0}
@media(min-width:1000px){.split{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px 32px;align-items:start}
.split p,.split li{max-width:80ch}
.split>*>:first-child{margin-top:0}.split>*>:last-child{margin-bottom:0}.split .recipe>li:last-child{padding-bottom:0}.split .recipe{margin:0}.split h4.sub{margin:0 0 8px}
.split .walk,.split .recipe,.split .callout{max-width:none}
.split .grades{grid-template-columns:1fr;margin:0}.split .grades div{display:grid;grid-template-columns:150px 1fr;gap:12px;align-items:baseline;padding:9px 14px;border-right:0;border-bottom:1px solid var(--line)}.split .grades div:last-child{border-bottom:0}.split .grades b{margin:0}}
.mhead{display:flex;align-items:baseline;gap:14px;margin-bottom:10px}
.method .mhead h3{font-size:22px;margin:0;letter-spacing:-.015em}
.mnum{font:600 13px ui-monospace,Menlo,monospace;color:var(--up);border:1px solid var(--line);padding:2px 8px;border-radius:3px}
.method h4{font-size:16px;margin:0 0 6px}.method h4.sub{margin:28px 0 8px;font-size:17px}
.method .taxonomy-intro{display:block;max-width:80ch;margin:20px 0 0;color:var(--ink);column-count:1}
.method .taxonomy-intro>div{display:contents}
.method .taxonomy-intro p{color:var(--ink);margin:0 0 14px;max-width:none;line-height:1.65;text-wrap:pretty}

.fcards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;margin:16px 0}
.fcard{display:flex;flex-direction:column;border:1px solid var(--line);background:var(--card);padding:16px;min-width:0}
.fcard p{font-size:14px;margin:8px 0 0}.fcard pre.code{margin:10px 0 12px;flex:1;white-space:pre;overflow:hidden;font-size:11.5px}
.fk{display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px}
.ftag{font-size:10.5px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;padding:2px 8px;border-radius:3px;background:var(--track);color:var(--ink2)}
.ftag.in{background:var(--okbg);color:var(--okink)}.ftag.gt{background:var(--exbg);color:var(--exink)}
.fm{font-size:12px;color:var(--ink3)}
.expand{align-self:flex-start;display:inline-flex;align-items:center;gap:8px;font:inherit;font-size:13px;font-weight:600;color:var(--ink);background:var(--card);border:1px solid var(--ink3);padding:7px 12px;border-radius:3px;cursor:pointer}
.expand:hover{background:var(--ink);color:var(--card);border-color:var(--ink)}
.expand:focus-visible,#filedlg button:focus-visible{outline:2px solid var(--up);outline-offset:2px}
.callout{border-left:3px solid var(--up);background:var(--track);padding:12px 16px;margin:0 0 12px;font-size:15px;line-height:1.7;max-width:76ch}
.walk{margin:22px 0;max-width:780px}
.wstep{display:grid;grid-template-columns:48px 1fr;gap:16px;padding:18px 0;border-top:1px solid var(--line)}
.wstep:last-child{border-bottom:1px solid var(--line)}
.wn{font:600 14px ui-monospace,Menlo,monospace;color:var(--up);padding-top:2px}
.wbody p{margin:0 0 6px;font-size:15px}.wbody .pick{color:var(--ink)}
.grades{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));border:1px solid var(--line);margin:20px 0}
.grades div{padding:14px 16px;border-right:1px solid var(--line)}.grades div:last-child{border-right:0}
.grades b{display:block;font-size:14px;margin-bottom:4px}.grades span{font-size:13.5px;color:var(--ink2);line-height:1.5}
.grades b::before{content:"";display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:8px;background:var(--ink3)}
.grades .g4::before{background:#2f9e5b}.grades .g3::before{background:#8cc152}.grades .g2::before{background:#e0a31f}.grades .g1::before{background:#d9534f}
.recipe{list-style:none;counter-reset:r;margin:22px 0;padding:0;max-width:780px}
.recipe>li{counter-increment:r;position:relative;padding:0 0 12px 48px;margin:0;max-width:none}
.recipe>li::before{content:counter(r);position:absolute;left:0;top:-2px;width:32px;height:32px;border:1px solid var(--ink3);border-radius:50%;display:grid;place-items:center;font:600 13px ui-monospace,Menlo,monospace;color:var(--ink)}
.recipe>li:not(:last-child)::after{content:"";position:absolute;left:16px;top:34px;bottom:4px;width:1px;background:var(--line)}
.recipe p{margin:0 0 8px}.method ul li{margin-bottom:6px}
#filedlg{width:min(1800px,96vw);height:min(92vh,1100px);padding:0;border:1px solid var(--line);background:var(--card);color:var(--ink);box-shadow:0 24px 70px rgba(0,0,0,.35)}
#filedlg[open]{display:flex;flex-direction:column}#filedlg::backdrop{background:rgba(10,14,20,.6)}
.fdbar{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 16px;border-bottom:1px solid var(--line);flex:none;flex-wrap:wrap}
.fdt{display:flex;flex-direction:column;min-width:0}.fdt b{font:600 14px ui-monospace,Menlo,Consolas,monospace;overflow-wrap:anywhere}.fdt span{font-size:12px;color:var(--ink3)}
.fdctl{display:flex;gap:8px;align-items:center}
.fdctl button{font:inherit;font-size:13px;padding:6px 12px;border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:3px;cursor:pointer}
.fdctl button:hover{border-color:var(--ink3)}.fdctl .fdx{font-size:22px;line-height:1;padding:3px 11px;display:block}
#fdbody{margin:0;padding:16px 20px;flex:1;overflow:auto;font:12.5px/1.6 ui-monospace,Menlo,Consolas,monospace;background:var(--track);color:var(--ink);white-space:pre-wrap;overflow-wrap:anywhere;tab-size:2}
#fdtree{display:none;margin:0;padding:14px 20px 24px;flex:1;min-width:0;overflow:auto;background:var(--track);font:13px/1.65 ui-monospace,Menlo,Consolas,monospace}
#filedlg.tree #fdbody{display:none}#filedlg.tree #fdtree{display:block}
.tree-json{width:100%;min-width:0;color:var(--ink)}.tree-node{margin-left:22px}
.tree-node>summary{cursor:pointer;list-style:none;padding:1px 4px;border-radius:2px;white-space:normal;overflow-wrap:anywhere;color:var(--ink)}
.tree-node>summary::-webkit-details-marker{display:none}.tree-node>summary::before{content:'▸';display:inline-block;width:16px;color:var(--ink3)}
.tree-node[open]>summary::before{content:'▾'}
.tree-cat>summary{font-weight:700}.tree-sub>summary{font-weight:650}
.tree-line{padding:1px 4px 1px 42px;white-space:normal;overflow-wrap:anywhere;word-break:normal}
.tree-key{color:var(--syntax-key);font-weight:600}.tree-punc{color:var(--ink3)}.tree-string{color:var(--syntax-string)}
.tree-cat>summary .tree-key{color:var(--up)}.tree-sub>summary .tree-key{color:var(--syntax-sub)}
.fdview[hidden]{display:none}.fdview{padding:6px 10px!important}
html.fdlock{overflow:hidden}
@media(max-width:720px){.msec{margin-top:44px}.method .lead{font-size:16.5px}.wstep{grid-template-columns:36px 1fr;gap:10px}.recipe>li{padding-left:44px}.grades div{border-right:0;border-bottom:1px solid var(--line)}}
"""

METHOD_JS = r"""
(function(){
const DATA=JSON.parse(document.getElementById('data').textContent),F=DATA.files||{};
const dlg=document.getElementById('filedlg');if(!dlg)return;
const $=id=>document.getElementById(id);let cur=null;
function open(k){const f=F[k];if(!f)return;cur=f;
$('fdname').textContent=f.name;
const n=f.text.split('\n').length-(f.text.endsWith('\n')?1:0),b=new Blob([f.text]).size;
$('fdmeta').textContent=n+' lines \u00b7 '+(b>=1024?(b/1024).toFixed(1)+' KB':b+' bytes');
$('fdbody').textContent=f.text;$('fdbody').scrollTop=0;$('fdcopy').textContent='Copy';
const isTax=k==='taxonomy';dlg.classList.toggle('tree',isTax);$('fdtreebtn').hidden=!isTax;$('fdall').hidden=!isTax;
if(isTax){try{$('fdtree').innerHTML=treeHTML(JSON.parse(f.text));$('fdtreebtn').textContent='Raw JSON';$('fdall').textContent='Collapse all';}catch(_){$('fdtree').textContent='Could not parse schema JSON';}}
document.documentElement.classList.add('fdlock');dlg.showModal();(isTax?$('fdtree'):$('fdbody')).focus();}
function treeHTML(schema){const E=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const key=k=>'<span class="tree-key">"'+E(k)+'"</span>',str=v=>'<span class="tree-string">"'+E(v||'')+'"</span>',p=x=>'<span class="tree-punc">'+x+'</span>';
const line=(k,v,last)=>'<div class="tree-line">'+key(k)+p(': ')+str(v)+(last?'':p(','))+'</div>';
const cats=Object.entries(schema.categories||{});return '<div class="tree-json"><div class="tree-line">'+key('categories')+p(': {')+'</div>'+cats.map(([ck,c],ci)=>{
const subs=Object.entries(c.subcategories||{});return '<details class="tree-node tree-cat" open><summary>'+key(ck)+p(': {')+'</summary>'+line('description',c.description,false)+'<div class="tree-line">'+key('subcategories')+p(': {')+'</div>'+subs.map(([sk,s],si)=>{
const labels=Object.entries(s.labels||{});return '<details class="tree-node tree-sub"><summary>'+key(sk)+p(': {')+'</summary>'+line('description',s.description,false)+'<div class="tree-line">'+key('labels')+p(': {')+'</div>'+labels.map(([lk,ld],li)=>'<div class="tree-line tree-label">'+key(lk)+p(': ')+str(ld)+(li===labels.length-1?'':p(','))+'</div>').join('')+'<div class="tree-line">'+p('}')+(si===subs.length-1?'':p(','))+'</div></details>';
}).join('')+'<div class="tree-line">'+p('}')+'</div><div class="tree-line">'+p('}')+(ci===cats.length-1?'':p(','))+'</div></details>';
}).join('')+'<div class="tree-line">'+p('}')+'</div></div>';}
document.addEventListener('click',e=>{const b=e.target.closest('[data-file]');if(b){open(b.dataset.file);return;}
if(e.target===dlg)dlg.close();});
$('fdclose').addEventListener('click',()=>dlg.close());
 $('fdtreebtn').addEventListener('click',()=>{const treeMode=!dlg.classList.contains('tree');dlg.classList.toggle('tree',treeMode);$('fdtreebtn').textContent=treeMode?'Raw JSON':'Schema view';(treeMode?$('fdtree'):$('fdbody')).focus();});
$('fdall').addEventListener('click',()=>{const nodes=[...$('fdtree').querySelectorAll('details')],expand=nodes.some(n=>!n.open);nodes.forEach(n=>n.open=expand);$('fdall').textContent=expand?'Collapse all':'Expand all';});
dlg.addEventListener('close',()=>document.documentElement.classList.remove('fdlock'));
$('fdcopy').addEventListener('click',async()=>{if(!cur)return;const btn=$('fdcopy');
try{await navigator.clipboard.writeText(cur.text);btn.textContent='Copied';}
catch(_){const r=document.createRange();r.selectNodeContents($('fdbody'));const s=getSelection();s.removeAllRanges();s.addRange(r);btn.textContent='Selected';}
setTimeout(()=>{btn.textContent='Copy';},1600);});
$('fddl').addEventListener('click',()=>{if(!cur)return;const a=document.createElement('a');
a.href=URL.createObjectURL(new Blob([cur.text],{type:'application/json'}));a.download=cur.name;
document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),1000);});
})();
"""
# ---- END NEW METHOD SECTION ----


def method_files(facts_path: Path | None, taxonomy_path: Path | None, truth_path: Path | None) -> dict[str, dict[str, str]]:
    """Raw text of the three method files, so the page can show them in a modal."""
    found: dict[str, dict[str, str]] = {}
    for key, path in (("facts", facts_path), ("taxonomy", taxonomy_path), ("truth", truth_path)):
        if path is not None and path.exists():
            found[key] = {"name": path.name, "text": path.read_text(encoding="utf-8")}
        elif path is not None:
            print(f"Warning: {path} not found; its Expand button will be left out.")
    return found


def embed_image(src: str | None, limit: int = 4_000_000) -> str:
    """Inline the product photo as a data: URI so the report never hotlinks it (no CORS/referrer issues).

    Accepts an http(s) URL or a local file path. If it can't be fetched or is too large,
    the original string is returned and the page falls back to its drawn placeholder.
    """
    if not src or src.startswith("data:"):
        return src or ""
    import base64, mimetypes, urllib.request
    try:
        if src.startswith(("http://", "https://")):
            req = urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                blob = resp.read(limit + 1)
                mime = resp.headers.get_content_type()
        else:
            path = Path(src).expanduser()
            blob = path.read_bytes()
            mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
        if len(blob) > limit or not mime.startswith("image/"):
            raise ValueError("not an embeddable image")
        return f"data:{mime};base64,{base64.b64encode(blob).decode('ascii')}"
    except Exception as exc:  # network blocked, 403, missing file...
        print(f"Warning: could not embed product image ({exc}); the page will use a placeholder.")
        return src if src.startswith(("http://", "https://")) else ""


def render(reference_path: Path, results_dir: Path, out_path: Path, version: int | None = None,
           taxonomy_path: Path | None = None, product_image: str | None = DEFAULT_PRODUCT_IMAGE,
           facts_path: Path | None = None) -> None:
    reference_tree = read_json(reference_path)
    reference = flatten(reference_tree)
    if not reference:
        raise ValueError(f"No labeled facts found in {reference_path}")
    all_versions = version_metrics(reference, results_dir)
    available_versions = sorted(all_versions, key=int)
    if version is None or str(version) not in all_versions:
        if not available_versions:
            raise ValueError(f"No versioned result JSON files found in {results_dir}")
        version = int(available_versions[-1])

    models = []
    prefix = f"results_v{version}_"
    for path in sorted(results_dir.glob(f"{prefix}*.json")):
        metrics = score(reference, flatten(read_json(path)))
        metrics["name"] = path.stem.removeprefix(prefix)
        metrics["file"] = path.name
        models.append(metrics)
    if not models:
        raise ValueError(f"No result JSON files found in {results_dir}")
    models.sort(key=lambda m: (m["points"], m["label"]), reverse=True)

    sections = [
        f'<section class="card"><h2>{esc(breakdown_headline(models))}</h2>{render_breakdown(models)}</section>'
    ]
    trends: list[str] = []
    if len(all_versions) > 1:
        shared = sorted(set.intersection(*(set(scores) for scores in all_versions.values())))
        if shared:
            version_numbers = sorted(all_versions, key=int)
            by_latest = sorted(shared, key=lambda name: all_versions[version_numbers[-1]][name]["score"], reverse=True)
            trends.append(
                f'<section class="card"><h2>{esc(version_headline(version_numbers, all_versions, shared))}</h2>'
                f"{render_version_chart(version_numbers, all_versions, by_latest)}</section>"
            )

    data = {
        "tax": build_taxonomy(taxonomy_path, reference_tree),
        "ref": label_map(reference_tree),
        "runs": collect_runs(results_dir),
        "scores": {
            name: {v: round(all_versions[v][name]["score"], 1) for v in all_versions if name in all_versions[v]}
            for name in {n for per_version in all_versions.values() for n in per_version}
        },
        "info": {key: model_info(key) for key in {m["name"] for m in models} | set(collect_runs(results_dir))},
        "latest": str(version),
        "image": embed_image(product_image),
        "files": method_files(facts_path, taxonomy_path, reference_path),
        "top": models[0]["name"],
    }
    payload = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")

    headline = page_headline(models, version)
    report = f"""<!doctype html>
<html lang="en" data-theme="light"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Decision-model benchmark: structuring unstructured facts</title><style>{CSS}{PAGE_CSS}{METHOD_CSS}{LAYOUT_CSS}</style></head>
<body><main>{render_intro()}
<div class="shell"><div class="charts">{''.join(sections)}</div>{DIALOG_HTML}</div>
<div class="trends">{''.join(trends).replace('<div class="vgrid">', f'<div class="vgrid" style="--cols:{grid_cols(len(shared) if trends else 0)}">')}</div>
{render_method(data['tax'], len(reference), data['runs'], data['ref'], data['latest'], data['files'])}</main>{FILE_DIALOG_HTML}<div id="tip" role="tooltip" hidden></div>
<script type="application/json" id="data">{payload}</script><script>{JS}</script><script>{PAGE_JS}</script><script>{METHOD_JS}</script></body></html>"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"Wrote {out_path.resolve()} ({len(models)} models, {len(reference)} reference strings)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ground-truth", type=Path, default=Path("data/computer_systems_structured.json"))
    parser.add_argument("--facts", type=Path, default=Path("data/computer_systems_facts.json"),
                        help="The unstructured facts file shown in the Method section")
    parser.add_argument("--taxonomy", type=Path, default=Path("data/computer_systems_taxonomy.json"))
    parser.add_argument("--results-dir", type=Path, default=Path("results"))
    parser.add_argument("--out", type=Path, default=Path("results/model_comparison.html"))
    parser.add_argument("--product-image", default=DEFAULT_PRODUCT_IMAGE,
                        help="Photo URL for the product-page preview (empty string for none)")
    args = parser.parse_args()
    render(args.ground_truth, args.results_dir, args.out, taxonomy_path=args.taxonomy,
           product_image=args.product_image, facts_path=args.facts)


if __name__ == "__main__":
    main()
