"""Paid lever experiments on the exam: re-read selected passages from an enlarged crop of the scan.

Usage (repo root):
  uv run --frozen python benchmarks/exam/levers/reread.py LEVER --set tuning|held_out --cap-usd N

Levers:
  content   Flash read, then Flash re-reads footnotes, diacritic-dense and non-Latin blocks, and blocks
            holding a character seen at most twice in the page set (content triggers, not validator flags).
  tiebreak  Hydrogen read; where Flash's reading of the same block differs, Hydrogen re-reads that block
            from the enlarged crop. It is told which words differ but must read the image (never a blind pick).
  tables    Flash read, then Flash re-reads every table from one enlarged crop of the table area.

Output: benchmarks/exam/outputs/<base>+<lever>/<page>.json as processed `blocks`; pages not re-read keep
the base reading. Costs come from each response's own token counts; the run stops at the cap (in-flight
calls may overshoot it slightly). Exam pages are never used as prompt examples.
"""

from __future__ import annotations

import argparse
import difflib
import json
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.env import load_env
from akshara.core.hashes import nfc_text
from akshara.core.schema import load_prompt
from akshara.core.tags import parse_tagged_text
from akshara.extraction.normalize import strip_scanline_markers
from akshara.providers import ProviderRequest, ProviderSuccess, build_provider
from akshara.qa.exam import candidate_blocks, load_exam
from akshara.source.pdf_ingest import crop_normalized_bbox

EXAM = Path("benchmarks/exam")
RENDERS = Path("workspace/experiments/exam-v1/exam-g38-flash/evidence/renders")
PAD = 4  # crop margin in page units (0..1000); larger margins pulled in neighbouring passages
CROPS = Path("workspace/experiments/exam-v1/lever-crops")
FURNITURE = {"running_header", "folio", "noise", "scanner_residue"}
BASES = {"content": "g38-flash-exam-v1", "tiebreak": "g4-hydrogen-exam-v1", "tables": "g38-flash-exam-v1"}
READERS = {"content": "gemini-3.8-flash", "tiebreak": "gemini-4-hydrogen", "tables": "gemini-3.8-flash"}


def _special_share(text: str) -> float:
    letters = [c for c in text if unicodedata.category(c)[0] == "L"]
    return sum(1 for c in letters if ord(c) > 127) / max(1, len(letters))


def _non_latin(text: str) -> bool:
    return any(unicodedata.category(c)[0] == "L" and "LATIN" not in unicodedata.name(c, "LATIN") for c in text)


class Spend:
    def __init__(self, cap: float) -> None:
        self.cap, self.total, self.calls, self.lock = cap, 0.0, 0, Lock()

    def ok(self) -> bool:
        with self.lock:
            return self.total < self.cap

    def add(self, usd: float) -> None:
        with self.lock:
            self.total += usd
            self.calls += 1


def reread(
    provider: Any, page_no: int, bbox: list[int], hint: str, key: str, spend: Spend, *, table: bool
) -> list[dict] | None:
    if not spend.ok():
        return None
    # Crop from the same image the first read saw (sideways pages were already turned upright there).
    src = RENDERS / f"page_{page_no:04d}.oriented.png"
    src = src if src.is_file() else RENDERS / f"page_{page_no:04d}.png"
    crop = crop_normalized_bbox(src, bbox, CROPS / f"{key}.png", pad_norm=PAD)
    req = ProviderRequest(
        prompt=load_prompt("table_adjudicate" if table else "crop_recheck"),
        schema_name="page_extract_wire",
        image_paths=[str(crop)],
        dynamic_suffix=hint,
        settings={
            "system_instruction": load_prompt("page_extract_system"),
            "media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH",
            "thinking_level": "low",
            "max_output_tokens": 16384,
        },
    )
    res = provider.generate(req)
    if not isinstance(res, ProviderSuccess):
        return None
    spend.add(float(res.provenance.get("cost_estimate_usd") or 0.0))
    kept = [b for b in (res.data.get("blocks") or []) if b.get("type") not in FURNITURE]
    if table:
        return kept
    # Keep only passages whose vertical centre lies inside the original block, not a neighbour in the margin.
    cy0, cy1 = max(0, bbox[1] - PAD), min(1000, bbox[3] + PAD)
    inside = []
    for b in kept:
        box = b.get("bbox") or [0, 0, 1000, 1000]
        centre = cy0 + (box[1] + box[3]) / 2000 * (cy1 - cy0)
        if bbox[1] <= centre <= bbox[3]:
            inside.append(b)
    return inside


def _with_text(block: dict, tagged: str) -> dict:
    canonical, plain, spans = parse_tagged_text(strip_scanline_markers(nfc_text(tagged)))
    return {**block, "tagged_text": canonical, "plain_text": plain, "style_spans": [s.to_dict() for s in spans]}


def _same_passage(base_tagged: str, new_tagged: str, min_ratio: float = 0.85) -> str | None:
    """Trim a re-read to the span that lines up with the original passage (block outlines are loose, so
    crops pull in neighbouring lines) and accept it only as a correction of the same passage."""
    base = parse_tagged_text(base_tagged)[1]
    lines = new_tagged.split("\n")
    plains = [parse_tagged_text(line)[1] for line in lines]
    best: tuple[float, int, int] | None = None
    for i in range(len(lines)):
        for j in range(i + 1, len(lines) + 1):
            ratio = difflib.SequenceMatcher(None, base, "\n".join(plains[i:j]), autojunk=False).ratio()
            if best is None or ratio > best[0]:
                best = (ratio, i, j)
    if best is None or best[0] < min_ratio:
        return None
    return "\n".join(lines[best[1] : best[2]])


def _words(b: dict[str, Any]) -> list[str]:
    return str(b.get("plain_text") or "").split()


def run_page(lever: str, page: dict, provider: Any, spend: Spend) -> tuple[list[dict], int]:
    pg = int(page["scan"]["page"])
    exam_page_no = page["_exam_index"]
    base = candidate_blocks(
        json.loads((EXAM / "outputs" / BASES[lever] / f"{page['id']}.json").read_text(encoding="utf-8")),
        page_number=pg,
        page_count=int(page["scan"]["page_count"]),
    )
    rereads = 0
    if lever == "tables":
        rows = [b for b in base if b["type"] == "table_row" and b.get("bbox")]
        if not rows:
            return base, 0
        box = [
            min(b["bbox"][0] for b in rows),
            min(b["bbox"][1] for b in rows),
            max(b["bbox"][2] for b in rows),
            max(b["bbox"][3] for b in rows),
        ]
        got = reread(
            provider,
            exam_page_no,
            box,
            "Re-read every table row in this crop, cell by cell.",
            f"{page['id']}-table",
            spend,
            table=True,
        )
        new_rows = [b for b in (got or []) if b.get("type") == "table_row" and b.get("cells")]
        if not new_rows:
            return base, 0
        out, inserted = [], False
        for b in base:
            if b["type"] == "table_row":
                if not inserted:
                    for k, r in enumerate(new_rows):
                        nb = _with_text(
                            {**b, "block_id": f"{b['block_id']}-r{k}", "table_role": r.get("table_role")},
                            " | ".join(str(c.get("text") or "") for c in r["cells"]),
                        )
                        nb["cells"] = [
                            {**c, "plain_text": parse_tagged_text(str(c.get("text") or ""))[1]} for c in r["cells"]
                        ]
                        out.append(nb)
                    inserted = True
                continue
            out.append(b)
        return out, 1

    flash_blocks: list[dict] = []
    if lever == "tiebreak":
        flash_blocks = candidate_blocks(
            json.loads((EXAM / "outputs" / "g38-flash-exam-v1" / f"{page['id']}.json").read_text(encoding="utf-8")),
            page_number=pg,
            page_count=int(page["scan"]["page_count"]),
        )
    out = []
    for b in base:
        text = b.get("plain_text") or ""
        hint = ""
        if b["type"] in FURNITURE | {"illustration", "table_row"} or not b.get("bbox") or len(text) < 3:
            out.append(b)
            continue
        if lever == "content":
            trigger = b["type"] == "footnote" or _special_share(text) >= 0.02 or _non_latin(text)
            if not trigger:
                out.append(b)
                continue
            hint = "Transcribe this passage exactly as printed, letter by letter, keeping every accent, dot, macron and italic."
        else:
            best = max(
                flash_blocks,
                key=lambda f: difflib.SequenceMatcher(None, text, f.get("plain_text") or "", autojunk=False).ratio(),
                default=None,
            )
            mine, theirs = _words(b), _words(best or {})
            diffs = []
            for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, mine, theirs, autojunk=False).get_opcodes():
                if op != "equal":
                    diffs.append(f"'{' '.join(mine[i1:i2])}' / '{' '.join(theirs[j1:j2])}'")
            if not diffs or len(diffs) > 25:
                out.append(b)
                continue
            hint = (
                "Two earlier readings of this passage disagree at: " + "; ".join(diffs[:25]) + ". "
                "Look closely at the image and transcribe exactly what is printed there; neither earlier reading may be right."
            )
        got = reread(
            provider, exam_page_no, b["bbox"], hint, f"{page['id']}-{b['block_id']}-{lever}", spend, table=False
        )
        trimmed = _same_passage(
            b.get("tagged_text") or "", "\n".join(strip_scanline_markers(str(g.get("text") or "")) for g in got or [])
        )
        if trimmed is not None:
            out.append(_with_text(b, trimmed))
            rereads += 1
        else:
            out.append(b)
    return out, rereads


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("lever", choices=sorted(BASES))
    ap.add_argument("--set", required=True, choices=["tuning", "held_out"])
    ap.add_argument("--cap-usd", type=float, required=True)
    args = ap.parse_args()
    load_env()
    provider = build_provider("gemini", READERS[args.lever])
    spend = Spend(args.cap_usd)
    pages = load_exam(EXAM)["pages"]
    for i, p in enumerate(pages, start=1):
        p["_exam_index"] = i
    chosen = [p for p in pages if p["set"] == args.set]
    name = f"{BASES[args.lever]}+{args.lever}"
    CROPS.mkdir(parents=True, exist_ok=True)

    def one(p: dict) -> tuple[str, int]:
        blocks, n = run_page(args.lever, p, provider, spend)
        prov = {"base": BASES[args.lever], "lever": args.lever, "reader": READERS[args.lever], "rereads": n}
        atomic_write_json(EXAM / "outputs" / name / f"{p['id']}.json", {"blocks": blocks, "provenance": prov})
        return p["id"], n

    with ThreadPoolExecutor(max_workers=6) as pool:
        done = list(pool.map(one, chosen))
    print(
        json.dumps(
            {
                "candidate": name,
                "set": args.set,
                "pages": len(done),
                "rereads": sum(n for _, n in done),
                "calls": spend.calls,
                "spent_usd": round(spend.total, 4),
            }
        )
    )


if __name__ == "__main__":
    main()
