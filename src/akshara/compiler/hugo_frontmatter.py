"""YAML frontmatter serializer extracted from render_hugo.py (D52 size ratchet)."""

from __future__ import annotations

import json
from typing import Any


def _yaml_scalar(val: Any) -> str:
    if val is None:
        return '""'
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    return json.dumps(str(val).replace("\r\n", "\n").replace("\r", "\n"), ensure_ascii=False)


def _dump_yaml_list(items: list[Any], indent: int) -> list[str]:
    pad = " " * indent
    lines: list[str] = []
    for item in items:
        if isinstance(item, dict):
            if not item:
                lines.append(f"{pad}- {{}}")
            else:
                first = True
                for dk, dv in item.items():
                    prefix = f"{pad}- " if first else f"{pad}  "
                    first = False
                    lines.extend(_dump_yaml_kv(dk, dv, indent + 2, prefix=prefix))
        elif isinstance(item, list):
            if not item:
                lines.append(f"{pad}- []")
            else:
                lines.append(f"{pad}-")
                lines.extend(_dump_yaml_list(item, indent + 2))
        else:
            lines.append(f"{pad}- {_yaml_scalar(item)}")
    return lines


def _dump_yaml_kv(
    key: str,
    val: Any,
    indent: int,
    *,
    prefix: str | None = None,
) -> list[str]:
    pad = " " * indent
    head = f"{prefix if prefix is not None else pad}{key}"
    if isinstance(val, dict):
        if not val:
            return [f"{head}: {{}}"]
        return [f"{head}:", *_dump_yaml_lines(val, indent + 2)]
    if isinstance(val, list):
        if not val:
            return [f"{head}: []"]
        return [f"{head}:", *_dump_yaml_list(val, indent + 2)]
    if isinstance(val, str) and "\n" in val.replace("\r\n", "\n").rstrip("\n"):
        norm = val.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
        if norm and not norm[0].isspace():
            inner_pad = " " * (indent + 2)
            out = [f"{head}: |-"]
            for ln in norm.split("\n"):
                out.append(f"{inner_pad}{ln}" if ln else "")
            return out
    return [f"{head}: {_yaml_scalar(val)}"]


def _dump_yaml_lines(obj: dict[str, Any], indent: int = 0) -> list[str]:
    lines: list[str] = []
    for key, val in obj.items():
        lines.extend(_dump_yaml_kv(key, val, indent))
    return lines


def dump_hugo_frontmatter_md(frontmatter: dict[str, Any], body: str) -> str:
    """Serialize YAML frontmatter + Markdown/HTML body with zero external YAML dependency."""
    yml = "\n".join(_dump_yaml_lines(frontmatter))
    return f"---\n{yml}\n---\n\n{body.rstrip()}\n"
