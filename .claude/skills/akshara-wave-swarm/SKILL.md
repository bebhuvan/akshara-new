---
name: akshara-wave-swarm
description: >-
  Slim coordination overlay for running multi-book archival digitization waves in akshara_new
  with /swarm: branch isolation, pre-authorized cost caps, single-writer discipline, laptop
  CPU/RAM concurrency limits, and blind D74 review.
---

# Akshara Wave Swarm (Coordination Overlay)

Use `AGENTS.md` (supreme law) alongside `akshara-book` (Loop 1), `akshara-audit` (proofing), `akshara-change` (Loop 2), and `verify-before-claiming`. This overlay adds only `/swarm` coordination and safety bounds—choose worker count and roles dynamically for the actual wave rather than running a fixed bureaucratic roster.

## Hard Swarm Invariants
1. **Branch & git safety:** Work from a clean tree on `swarm/wave-<YYYY-MM-DD>`. Never run two swarms in one checkout, and never merge to `main` or `git push` unattended.
2. **Pre-authorized spend (`AGENTS.md` §B6):** Require explicit pre-authorized target books/IA IDs, per-book + total `--cost-ceiling-usd` caps, and whether Loop 2 (`src/akshara/`) is enabled before starting.
3. **Many critics, one writer:** Keep Loop 1 book-runners on disjoint `book_id`s with `src/akshara/`, `prompts/`, `schemas/`, and `CATALOG_STATUS.md` read-only. If Loop 2 is authorized, assign a **single writer** (`workspace="share"`) gated by the Rule of Three (`>= 3` books or broken `§C2` invariant) and a **blind second-reader (`D74`)** capped at `2` review rounds.
4. **Laptop CPU/RAM safety (mandatory):** Never run multiple heavy local jobs (`compile`, `pytest`, `./verify`, `validate-edition`, PyMuPDF batch renders) concurrently—run them **strictly sequentially (`1` process)** prefixed with `OMP_NUM_THREADS=2 RAYON_NUM_THREADS=2 nice -n 10`, and keep at most `2` read-only audit scouts active at once.
5. **Blind-first adjudication & anti-inflation:** Any high-stakes scan claim (table digits, diacritics, 6pt footnotes, `<unclear>`) must be transcribed blind from a 300-DPI crop before reading the scout's claim. Do not invent findings or Loop 2 code changes if Loop 1 + Plane-2 book corrections already leave the wave clean.
6. **Clean handoff:** Keep scratch scripts and `findings.jsonl` in `<appDataDir>/brain/<conversation-id>/scratch/` (never repo root or `docs/`). End with `akshara doctor`, clean `git status`, before/after shelf metrics, spend vs. cap, Passports + verdicts (`SHIP`/`HOLD`/`QUARANTINE_FOR_LOOP_2`), and an explicit **"Not checked"** list.
