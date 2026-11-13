"""List every table cell where Flash and Hydrogen disagree on the table-check pages (free; DECISIONS.md D17).

Rows are aligned with the exam's own 2D table alignment, so a merged or split row is one disagreement, not a
cascade. Writes benchmarks/table_check/disagreements.json for adjudication against the scans.
"""

from __future__ import annotations

import json
from pathlib import Path

from akshara.validation.exam import _prepare, _table_rows, candidate_blocks

HERE = Path("benchmarks/table_check")
A, B = "gemini-3.8-flash", "gemini-4-hydrogen"


def rows(model: str, page: dict) -> list[list[str]]:
    doc = json.loads((HERE / "outputs" / model / f"{page['id']}.json").read_text(encoding="utf-8"))
    blocks = [
        _prepare(b, is_ref=False) for b in candidate_blocks(doc, page_number=page["page"], page_count=page["page"])
    ]
    return [[c.text for c in r] for r in _table_rows(blocks)]


def align(ra: list[list[str]], rb: list[list[str]]) -> list[tuple[list[str] | None, list[str] | None]]:
    """Needleman-Wunsch over rows; cost of a pair = differing cells."""

    def cost(x, y):
        w = max(len(x), len(y))
        return sum((x[i] if i < len(x) else None) != (y[i] if i < len(y) else None) for i in range(w))

    m, n = len(ra), len(rb)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        dp[i][0] = dp[i - 1][0] + len(ra[i - 1])
    for j in range(1, n + 1):
        dp[0][j] = dp[0][j - 1] + len(rb[j - 1])
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            dp[i][j] = min(
                dp[i - 1][j - 1] + cost(ra[i - 1], rb[j - 1]),
                dp[i - 1][j] + len(ra[i - 1]),
                dp[i][j - 1] + len(rb[j - 1]),
            )
    out, i, j = [], m, n
    while i or j:
        if i and j and dp[i][j] == dp[i - 1][j - 1] + cost(ra[i - 1], rb[j - 1]):
            out.append((ra[i - 1], rb[j - 1]))
            i, j = i - 1, j - 1
        elif i and dp[i][j] == dp[i - 1][j] + len(ra[i - 1]):
            out.append((ra[i - 1], None))
            i -= 1
        else:
            out.append((None, rb[j - 1]))
            j -= 1
    return out[::-1]


def main() -> None:
    pages = json.loads((HERE / "pages.json").read_text(encoding="utf-8"))["pages"]
    report, totals = (
        [],
        {"cells": 0, "numeric_cells": 0, "differing_cells": 0, "differing_numeric_cells": 0, "unpaired_rows": 0},
    )
    for page in pages:
        diffs = []
        for row_a, row_b in align(rows(A, page), rows(B, page)):
            if row_a is None or row_b is None:
                totals["unpaired_rows"] += 1
                diffs.append({"kind": "row only in " + (B if row_a is None else A), "row": row_a or row_b})
                continue
            for k in range(max(len(row_a), len(row_b))):
                ca = row_a[k] if k < len(row_a) else None
                cb = row_b[k] if k < len(row_b) else None
                numeric = any(ch.isdigit() for ch in (ca or "") + (cb or ""))
                totals["cells"] += 1
                totals["numeric_cells"] += numeric
                if ca != cb:
                    totals["differing_cells"] += 1
                    totals["differing_numeric_cells"] += numeric
                    diffs.append(
                        {"kind": "cell", "col": k, "flash": ca, "hydrogen": cb, "numeric": numeric, "row_flash": row_a}
                    )
        report.append({"id": page["id"], "differences": diffs})
        print(
            f"{page['id']:40} differing cells {sum(d['kind'] == 'cell' for d in diffs):4}  numeric {sum(d.get('numeric', False) for d in diffs):4}  unpaired rows {sum(d['kind'] != 'cell' for d in diffs)}"
        )
    print(json.dumps(totals))
    (HERE / "disagreements.json").write_text(
        json.dumps({"totals": totals, "pages": report}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
