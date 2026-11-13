"""Paid lever experiments on the exam that re-read whole pages, using the pipeline's own request builder,
page images and settings, so the only difference from the base read is the lever itself.

Usage (repo root):
  uv run --frozen python benchmarks/exam/levers/fullpage.py VARIANT --set tuning|held_out --cap-usd N

Variants (all write benchmarks/exam/outputs/<variant>/<page>.json):
  flash-repeat     the plain Flash read again, to measure run-to-run noise
  flash-format     Flash with an extra instruction to capture italics and small capitals exactly
  flash-conventions  Flash with this book's own recurring printed spellings (from its first full pass)
                   as a reference note; pages from books without a stored full run are skipped
  flash-high       Flash with thinking_level high
  hydrogen-high    Hydrogen with thinking_level high
  hydrogen-conventions  Hydrogen with the same book spelling note as flash-conventions
  flash-formatpass the stored Flash read plus a second, formatting-only pass; a block takes the new
                   styling only if its letters are unchanged, so this pass can never alter text
"""

from __future__ import annotations

import argparse
import json
import tomllib
import unicodedata
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from akshara.core.atomic import atomic_write_json
from akshara.core.env import load_env
from akshara.core.schema import load_prompt
from akshara.extraction.pipeline import _build_page_request
from akshara.providers import ProviderRequest, ProviderSuccess, build_provider
from akshara.validation.exam import candidate_blocks, load_exam

EXAM = Path("benchmarks/exam")
RENDERS = Path("workspace/experiments/exam-v1/exam-g38-flash/evidence/renders")
FORMAT_NOTE = (
    "Typography matters as much as letters: wrap every word printed in italic in <i>...</i> (including an "
    "accent or full stop inside the italic word), small capitals in <sc>...</sc> with the letters as printed, "
    "and bold in <b>...</b>. Never add, drop or change a letter or accent to do this."
)
FORMAT_PASS_PROMPT = (
    "You are given a page image and an earlier transcription of it as JSON blocks. Return the same blocks with "
    "exactly the same letters, accents, punctuation and line breaks, changing ONLY the inline style tags so they "
    "match the print: <i> for italic, <sc> for small capitals, <b> for bold, <sup> for superscript. Do not "
    "correct, modernize or re-read the text; if a letter looks wrong, leave it as given."
)
VARIANTS = {
    "flash-repeat": ("gemini-3.8-flash", "low"),
    "flash-format": ("gemini-3.8-flash", "low"),
    "flash-conventions": ("gemini-3.8-flash", "low"),
    "flash-high": ("gemini-3.8-flash", "high"),
    "hydrogen-high": ("gemini-4-hydrogen", "high"),
    "hydrogen-conventions": ("gemini-4-hydrogen", "low"),
    "flash-formatpass": ("gemini-3.8-flash", "low"),
}


def book_conventions(book: str) -> str | None:
    """The book's own recurring marked spellings, from its first full pass, as a reference note."""
    toml = Path(f"books/{book}/book.toml")
    if not toml.is_file():
        return None
    run = tomllib.loads(toml.read_text(encoding="utf-8"))["book"].get("active_run_id")
    ir = Path(f"workspace/runs/{book}/{run}/ir/blocks.json")
    if not ir.is_file():
        return None
    words = Counter()
    for b in json.loads(ir.read_text(encoding="utf-8"))["blocks"]:
        for w in (b.get("plain_text") or "").split():
            w = w.strip(".,;:()[]'\"‘’“”—")
            if any(ord(c) > 127 and unicodedata.category(c)[0] == "L" for c in w):
                words[unicodedata.normalize("NFC", w)] += 1
    common = [w for w, n in words.most_common(60) if n >= 3]
    if not common:
        return None
    return (
        "For reference only, this book's printer elsewhere spells these recurring words as: "
        + ", ".join(common)
        + ". Transcribe only what this page shows: never add, remove or change an accent to match this list."
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("variant", choices=sorted(VARIANTS))
    ap.add_argument("--set", required=True, choices=["tuning", "held_out"])
    ap.add_argument("--cap-usd", type=float, required=True)
    args = ap.parse_args()
    load_env()
    model, thinking = VARIANTS[args.variant]
    provider = build_provider("gemini", model)
    system_prompt, extract_prompt = load_prompt("page_extract_system"), load_prompt("page_extract")
    pages = load_exam(EXAM)["pages"]
    spent, calls, lock = [0.0], [0], Lock()

    def one(index_page: tuple[int, dict]) -> str:
        n, page = index_page
        with lock:
            if spent[0] >= args.cap_usd:
                return f"{page['id']}: skipped (cap)"
        png = RENDERS / f"page_{n:04d}.oriented.png"
        png = png if png.is_file() else RENDERS / f"page_{n:04d}.png"
        settings = {"media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH", "thinking_level": thinking}
        if args.variant == "flash-formatpass":
            base_doc = json.loads(
                (EXAM / "outputs" / "g38-flash-exam-v1" / f"{page['id']}.json").read_text(encoding="utf-8")
            )
            req = ProviderRequest(
                prompt=FORMAT_PASS_PROMPT,
                schema_name="page_extract_wire",
                image_paths=[str(png)],
                dynamic_suffix="Earlier transcription:\n" + json.dumps(base_doc["wire"], ensure_ascii=False),
                settings={**settings, "system_instruction": system_prompt, "max_output_tokens": 16384},
            )
        else:
            hint = ""
            if args.variant == "flash-format":
                hint = FORMAT_NOTE
            elif args.variant in {"flash-conventions", "hydrogen-conventions"}:
                hint = book_conventions(page["id"].rsplit("-p", 1)[0]) or ""
                if not hint:
                    return f"{page['id']}: skipped (no stored full run for this book)"
            req = _build_page_request(
                png_path=png,
                page_number=n,
                total_pages=len(pages),
                settings=settings,
                system_prompt=system_prompt,
                extract_prompt=extract_prompt,
                cache_name=None,
                book_glossary_hint=hint,
            )
        res = provider.generate(req)
        if not isinstance(res, ProviderSuccess):
            return f"{page['id']}: failed {res.kind.value}"
        with lock:
            spent[0] += float(res.provenance.get("cost_estimate_usd") or 0.0)
            calls[0] += 1
        doc = {"wire": res.data, "provenance": {**res.provenance, "variant": args.variant}}
        if args.variant == "flash-formatpass":
            doc = merge_styles_only(base_doc, res.data, page)
        atomic_write_json(EXAM / "outputs" / args.variant / f"{page['id']}.json", doc)
        return f"{page['id']}: ok"

    chosen = [(n, p) for n, p in enumerate(pages, start=1) if p["set"] == args.set]
    with ThreadPoolExecutor(max_workers=8) as pool:
        notes = list(pool.map(one, chosen))
    print(
        json.dumps(
            {
                "variant": args.variant,
                "set": args.set,
                "calls": calls[0],
                "spent_usd": round(spent[0], 4),
                "not_ok": [x for x in notes if not x.endswith(": ok")],
            },
            ensure_ascii=False,
        )
    )


def merge_styles_only(base_doc: dict, styled_wire: dict, page: dict) -> dict:
    """Take a block's new styling only where its letters are unchanged; otherwise keep the base block."""
    kw = {"page_number": int(page["scan"]["page"]), "page_count": int(page["scan"]["page_count"])}
    base = candidate_blocks(base_doc, **kw)
    styled = candidate_blocks({"wire": styled_wire}, **kw)
    by_letters = {}
    for s in styled:
        by_letters.setdefault(" ".join((s.get("plain_text") or "").split()), s)
    out, taken = [], 0
    for b in base:
        twin = by_letters.get(" ".join((b.get("plain_text") or "").split()))
        if twin is not None and b["type"] != "table_row":
            out.append({**b, "tagged_text": twin["tagged_text"], "style_spans": twin.get("style_spans", [])})
            taken += 1
        else:
            out.append(b)
    return {
        "blocks": out,
        "provenance": {"variant": "flash-formatpass", "styled_blocks_taken": taken, "blocks": len(base)},
    }


if __name__ == "__main__":
    main()
