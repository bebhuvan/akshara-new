"""Read a page check's pages with one reader, exactly as the exam reads pages (DECISIONS.md D17, D20).

Same request builder, prompts and settings as the pipeline's primary read; no rescues, no table double-checks,
no spelling note. Pages are rendered with the pipeline's renderer (300 DPI target, native pixels kept).

  uv run --frozen python benchmarks/table_check/read_pages.py render [--check accent_check]   # free: images
  uv run --frozen python benchmarks/table_check/read_pages.py MODEL --cap-usd N [--check ...] # paid: one reader
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

from akshara.core.atomic import atomic_write_json
from akshara.core.env import load_env
from akshara.core.schema import load_prompt
from akshara.extraction.page_requests import build_page_request as _build_page_request
from akshara.providers import ProviderSuccess, build_provider
from akshara.source.pdf_ingest import inspect_and_render_page

HERE = Path("benchmarks/table_check")
RENDERS = Path("workspace/experiments/table-check/renders")


def use_check(name: str) -> None:
    """Point the script at another page check folder (`benchmarks/<name>/pages.json`)."""
    global HERE, RENDERS
    HERE = Path("benchmarks") / name
    RENDERS = Path("workspace/experiments") / name.replace("_", "-") / "renders"


MODELS = ("gemini-3.8-flash", "gemini-4-hydrogen")


def pages() -> list[dict]:
    return json.loads((HERE / "pages.json").read_text(encoding="utf-8"))["pages"]


def render() -> None:
    for p in pages():
        pf = inspect_and_render_page(p["pdf"], p["page"], RENDERS / f"{p['id']}.png", dpi=300, reuse_existing=True)
        print(p["id"], pf.render_px, "sideways?" if pf.likely_sideways else "")


def read(model: str, cap_usd: float) -> None:
    load_env()
    provider = build_provider("gemini", model)
    system_prompt, extract_prompt = load_prompt("page_extract_system"), load_prompt("page_extract")
    spent, lock = [0.0], Lock()
    out_dir = HERE / "outputs" / model

    def one(p: dict) -> str:
        if (out_dir / f"{p['id']}.json").is_file():
            return f"{p['id']}: ok (already read)"
        with lock:
            if spent[0] >= cap_usd:
                return f"{p['id']}: skipped (cap)"
        req = _build_page_request(
            png_path=RENDERS / f"{p['id']}.png",
            page_number=p["page"],
            total_pages=p["page"],
            settings={"media_resolution": "MEDIA_RESOLUTION_ULTRA_HIGH", "thinking_level": "low"},
            system_prompt=system_prompt,
            extract_prompt=extract_prompt,
            cache_name=None,
        )
        res = provider.generate(req)
        if not isinstance(res, ProviderSuccess):
            return f"{p['id']}: failed {res.kind.value}"
        with lock:
            spent[0] += float(res.provenance.get("cost_estimate_usd") or 0.0)
        atomic_write_json(out_dir / f"{p['id']}.json", {"wire": res.data, "provenance": res.provenance})
        return f"{p['id']}: ok"

    with ThreadPoolExecutor(max_workers=4) as pool:
        notes = list(pool.map(one, pages()))
    print(
        json.dumps({"model": model, "spent_usd": round(spent[0], 4), "not_ok": [n for n in notes if ": ok" not in n]})
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["render", *MODELS])
    ap.add_argument("--cap-usd", type=float)
    ap.add_argument("--check", default="table_check", choices=["table_check", "accent_check"])
    args = ap.parse_args()
    use_check(args.check)
    if args.what == "render":
        render()
    elif args.cap_usd is None:
        raise SystemExit("--cap-usd is required for a paid read")
    else:
        read(args.what, args.cap_usd)


if __name__ == "__main__":
    main()
