"""Canonical compiler inline-marker regular expressions shared across format renderers.

`BookAST` embeds inline apparatus and pagination tokens (`[[NOTE:...]]`, `[[ENDNOTE:...]]`,
`[[FOLIO:...]]`, `[[FNFOLIO:...]]`, `[[IDXLINK:...]]`) once during assembly (`AGENTS.md` §D3).
Defining their token patterns in one leaf module prevents regex drift and cross-renderer imports.
"""

from __future__ import annotations

import re

# HTML / Markdown inline-marker patterns (where `<sup>...</sup>` may wrap the token)
NOTE_PLACEHOLDER_SUP_RE = re.compile(r"<sup>\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]</sup>")
BARE_NOTE_PLACEHOLDER_RE = re.compile(r"\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\]")
OPT_SUP_NOTE_PLACEHOLDER_RE = re.compile(r"(?:<sup>)?\[\[NOTE:([^:\]]+):(?:(\d+):)?([^\]]+)\]\](?:</sup>)?")

ENDNOTE_PLACEHOLDER_SUP_RE = re.compile(r"<sup>\[\[ENDNOTE:([^:\]]+):([^:\]]+):(\d+):([^\]]+)\]\]</sup>")
BARE_ENDNOTE_PLACEHOLDER_RE = re.compile(r"\[\[ENDNOTE:([^:\]]+):([^:\]]+):(\d+):([^\]]+)\]\]")

FOLIO_PLACEHOLDER_RE = re.compile(r"\[\[FOLIO:(\d+):(.*?)\]\]")
FNFOLIO_PLACEHOLDER_RE = re.compile(r"\[\[FNFOLIO:(\d+):(.*?)\]\]")
ANY_FOLIO_PLACEHOLDER_RE = re.compile(r"\[\[(?:FN)?FOLIO:(\d+):(.*?)\]\]")

# Token-stream patterns used by `reading_html.py` and `render_typst.py`
NOTE_TOKEN_RE = re.compile(r"\[\[NOTE:([^:\]]+):(\d+):([^\]]*)\]\]")
ENDNOTE_TOKEN_RE = re.compile(r"\[\[ENDNOTE:([^:\]]+):([^:\]]+):(\d+):([^\]]*)\]\]")
FOLIO_TOKEN_RE = re.compile(r"\[\[(FN)?FOLIO:(\d+):([^\]]*)\]\]")
IDXLINK_TOKEN_RE = re.compile(r"\[\[IDXLINK:(\d+):([^\]]*)\]\]")
EDITORIAL_NOTE_PREFIX_RE = re.compile(r"^\s*(?:notes?\b|n\.?\s*b\.?\b)", re.IGNORECASE)
