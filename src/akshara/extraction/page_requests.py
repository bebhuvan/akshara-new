"""Shared page-extraction request builders, prerotated broadside orientation fixups, and cache-error guards."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from akshara.core.atomic import atomic_write_json
from akshara.core.schema import load_prompt
from akshara.providers import ProviderError, ProviderRequest, ProviderResult
from akshara.source.pdf_ingest import compose_orientations


def effective_page_png(renders_dir: Path, pnum: int, rotated_pages: set[int] | None = None) -> Path:
    """Return upright `.oriented.png` when leaf `pnum` was sideways-rotated, leaving raw `page_NNNN.png` immutable."""
    if rotated_pages and pnum in rotated_pages:
        oriented = renders_dir / f"page_{pnum:04d}.oriented.png"
        if oriented.is_file():
            return oriented
    return renders_dir / f"page_{pnum:04d}.png"


def wire_plain_text(wire_data: dict[str, Any] | None) -> str:
    """Extract plain text from raw wire blocks for diacritic-retention comparisons."""
    if not isinstance(wire_data, dict):
        return ""
    parts: list[str] = []
    for b in wire_data.get("blocks") or []:
        if b.get("type") in {"scanner_residue", "noise"}:
            continue
        if b.get("text"):
            parts.append(str(b["text"]))
        for c in b.get("cells") or []:
            if c.get("text"):
                parts.append(str(c["text"]))
    return " ".join(parts)


def join_hints(*hints: str) -> str:
    return " ".join(h for h in hints if h)


def build_page_request(
    *,
    png_path: Path,
    page_number: int,
    total_pages: int,
    settings: dict[str, Any],
    system_prompt: str,
    extract_prompt: str,
    cache_name: str | None,
    book_glossary_hint: str = "",
) -> ProviderRequest:
    req_settings: dict[str, Any] = {
        "media_resolution": settings.get("media_resolution", "MEDIA_RESOLUTION_ULTRA_HIGH"),
        "thinking_level": settings.get("thinking_level", "low"),
        "max_output_tokens": int(settings.get("max_output_tokens") or 65536),
    }
    if settings.get("service_tier"):
        req_settings["service_tier"] = settings["service_tier"]
    if cache_name:
        req_settings["cached_content"] = cache_name
        prompt_text = ""
    else:
        req_settings["system_instruction"] = system_prompt
        prompt_text = extract_prompt
    suffix = f"Physical PDF leaf {page_number} of {total_pages}."
    if book_glossary_hint:
        suffix = f"{suffix} {book_glossary_hint}"
    return ProviderRequest(
        prompt=prompt_text,
        schema_name="page_extract_wire",
        image_paths=[str(png_path)],
        dynamic_suffix=suffix,
        settings=req_settings,
    )


def fix_upside_down_prerotated_page(
    pnum: int,
    p_rec: dict[str, Any],
    p_blocks: list[dict[str, Any]],
    rotated_pages: set[int] | None,
    renders_dir: Path,
    *,
    raw_dir: Path | None = None,
    wire_json_path: Path | None = None,
    pre_rot_by_page: dict[int, str] | None = None,
) -> None:
    """When a pre-rotated broadside `.oriented.png` is still upside down, flip the image, preview, raw JSON, and block bboxes 180°."""
    if not rotated_pages or pnum not in rotated_pages:
        return
    base_rot = (pre_rot_by_page or {}).get(pnum) or p_rec.get("pre_rotation_applied")
    raw_path = wire_json_path or (raw_dir / f"page_{pnum:04d}.json" if raw_dir is not None else None)
    raw_obj: dict[str, Any] | None = None
    wire_obj: dict[str, Any] | None = None
    already_flipped = False
    if raw_path is not None and raw_path.is_file():
        raw_obj = json.loads(raw_path.read_text(encoding="utf-8"))
        if isinstance(raw_obj.get("wire"), dict):
            wire_obj = raw_obj["wire"]
            already_flipped = bool(wire_obj.get("prerotated_180_applied"))
    needs_flip = p_rec.get("page_orientation") == "upside_down"
    if not needs_flip and not already_flipped:
        if base_rot in {"rotated_cw_90", "rotated_ccw_90", "upside_down"} and not p_rec.get("pre_rotation_applied"):
            p_rec["pre_rotation_applied"] = str(base_rot)
        return
    oriented_png = renders_dir / f"page_{pnum:04d}.oriented.png"
    if oriented_png.is_file():
        from PIL import Image

        with Image.open(oriented_png) as im:
            im.transpose(Image.Transpose.ROTATE_180).save(oriented_png, format="PNG")
    preview_webp = renders_dir.parent / "sideways_previews" / f"page_{pnum:04d}.oriented_oriented_preview.webp"
    if preview_webp.is_file():
        from PIL import Image

        with Image.open(preview_webp) as pim:
            pim.transpose(Image.Transpose.ROTATE_180).save(preview_webp, format="WEBP", quality=80)

    flipped_rot: str | None = None
    if base_rot in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
        flipped_rot = compose_orientations(str(base_rot), "upside_down")
        if flipped_rot in {"rotated_cw_90", "rotated_ccw_90", "upside_down"}:
            if pre_rot_by_page is not None:
                pre_rot_by_page[pnum] = flipped_rot
            p_rec["pre_rotation_applied"] = flipped_rot
        else:
            if pre_rot_by_page is not None:
                pre_rot_by_page.pop(pnum, None)
            p_rec.pop("pre_rotation_applied", None)

    if already_flipped and not needs_flip:
        return
    for blk in p_blocks:
        bb = blk.get("bbox")
        if isinstance(bb, list) and len(bb) == 4 and bb != [0, 0, 1000, 1000]:
            x0, y0, x1, y1 = [int(v) for v in bb]
            blk["bbox"] = [max(0, 1000 - x1), max(0, 1000 - y1), min(1000, 1000 - x0), min(1000, 1000 - y0)]
    p_rec["page_orientation"] = "upright"
    if raw_path is not None and raw_obj is not None and wire_obj is not None:
        if wire_obj.get("page_orientation") == "upside_down":
            wire_obj["page_orientation"] = "upright"
            wire_obj["prerotated_180_applied"] = True
            for wblk in wire_obj.get("blocks") or []:
                wbb = wblk.get("bbox")
                if isinstance(wbb, list) and len(wbb) == 4 and wbb != [0, 0, 1000, 1000]:
                    x0, y0, x1, y1 = [int(v) for v in wbb]
                    wblk["bbox"] = [
                        max(0, 1000 - x1),
                        max(0, 1000 - y1),
                        min(1000, 1000 - x0),
                        min(1000, 1000 - y0),
                    ]
            atomic_write_json(raw_path, raw_obj)


def is_expired_or_invalid_cache_error(res: Any) -> bool:
    if not isinstance(res, ProviderError):
        return False
    msg = (res.message or "").lower()
    return any(
        tok in msg
        for tok in (
            "cachedcontent",
            "cached_content",
            "cache",
            "not found",
            "expired",
            "permission_denied",
            "invalid_argument",
            "404",
            "403",
        )
    )


def generate_page_extract_with_cache(
    *,
    provider: Any,
    png_path: Path,
    dynamic_suffix: str,
    system_prompt: str,
    extract_prompt: str,
    cache_name: str | None,
    service_tier: str | None,
    max_output_tokens: int,
    thinking_level: str = "low",
    media_resolution: str = "MEDIA_RESOLUTION_ULTRA_HIGH",
) -> tuple[ProviderResult, str | None]:
    prompt_fallback = extract_prompt or load_prompt("page_extract")
    base_settings: dict[str, Any] = {
        "media_resolution": media_resolution,
        "thinking_level": thinking_level,
        "max_output_tokens": max_output_tokens,
    }
    if service_tier:
        base_settings["service_tier"] = service_tier

    if cache_name:
        cached_req = ProviderRequest(
            prompt="",
            schema_name="page_extract_wire",
            image_paths=[str(png_path)],
            dynamic_suffix=dynamic_suffix,
            settings={**base_settings, "cached_content": cache_name},
        )
        res = provider.generate(cached_req)
        if not is_expired_or_invalid_cache_error(res):
            return res, cache_name
        uncached_req = ProviderRequest(
            prompt=prompt_fallback,
            schema_name="page_extract_wire",
            image_paths=[str(png_path)],
            dynamic_suffix=dynamic_suffix,
            settings={**base_settings, "system_instruction": system_prompt},
        )
        return provider.generate(uncached_req), None

    uncached_req = ProviderRequest(
        prompt=prompt_fallback,
        schema_name="page_extract_wire",
        image_paths=[str(png_path)],
        dynamic_suffix=dynamic_suffix,
        settings={**base_settings, "system_instruction": system_prompt},
    )
    return provider.generate(uncached_req), None
