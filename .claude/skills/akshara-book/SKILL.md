---
name: akshara-book
description: Run Loop 1 book digitization from discovery and source ingest through Batch extraction, Book Passport sign-off, and proofing without touching pipeline code. Use when asked to add, fetch, extract, compile, or sign off a new book or Loop 1 pack.
---

# Akshara book (Loop 1 conveyor)

Operating rules live in `AGENTS.md` §§B–E and `DECISIONS.md` (`D28`–`D30`, `D46`, `D61`, `D83`). This skill is the Loop 1 procedure only; read project facts from `CATALOG_STATUS.md`, `../akshara_radar/CATALOG_MASTER.md`, and `books/<book_id>/book.toml`.

## Strict Loop 1 firewall (`AGENTS.md` §D5, `D83`)

Only `books/<book_id>/` (`book.toml`, `scan_record.json`, `corrections/`, `human_pages/`, `scan_checks/`, `chapter_map.json`, `dossier.md`, `proof_ledger.json`) and `docs/LAB_NOTEBOOK.md` change during Loop 1 — never `src/akshara/`, `prompts/`, or `schemas/`. If a systemic compiler, validator, or prompt defect blocks a book, verdict it `QUARANTINE_FOR_LOOP_2` and hand the evidence to `akshara-change` separately.

## 1. Rights & source check ($0.00)

1. Check `../akshara_radar/CATALOG_MASTER.md` or `../akshara_radar/data/akshara_catalog.json` for public-domain status, `_jp2.zip` + `_scandata.xml` availability, PPI, and leaf count.
2. Run `uv run akshara books <query> --all` to confirm the title is not already registered in `books/` (including uncompiled queued titles).

## 2. Register & fetch ($0.00)

```bash
uv run akshara init-book <book_id> --title "<title>" --author "<author>" --year <YYYY> \
  --collection <collection> --archive-id <ia_id>
```

Set `reader_profile` and a one-line rationale in the created `books/<book_id>/book.toml` per `AGENTS.md` §D7. After owner confirmation for network download:

```bash
uv run akshara fetch-archive <book_id>
uv run akshara fetch-scan-record <book_id>
uv run akshara triage-pdf sources/<book_id>.originals.pdf
```

## 3. 10-page canary (owner approval required first)

Select ~10 stratified content pages (front matter, accents, footnotes, tables, index). State the exact dollar estimate and `--cost-ceiling-usd` cap (`AGENTS.md` §B6) and wait for owner approval before running any paid command:

```bash
uv run akshara extract <book_id> --kind experiment --run-id <canary_id> \
  --pages <p1,p2,...> --cost-ceiling-usd <cap>
```

For simplified transliteration (`D28`), run a second reader in `--kind experiment` with `--model <model>`. Inspect disagreements on scan crops (`.claude/skills/akshara-audit/render_page.py`) and log spend/metrics in `docs/LAB_NOTEBOOK.md`.

## 4. Full Batch extraction & compile (owner approval required first)

State the full-book Batch estimate and `--cost-ceiling-usd` cap and get owner approval:

```bash
uv run akshara extract <book_id> --kind canonical --run-id <run_id> --batch --cost-ceiling-usd <cap>
uv run akshara compile <book_id> --run-id <run_id> --set-active
```

## 5. Visual sign-off & proofing

Generate the `$0.00` 1-page visual Book Passport and contact sheets:

```bash
uv run akshara passport <book_id>
uv run akshara review-sheets <book_id>
```

Run `uv run akshara review-plates --book <book_id>` if the book has rotated plates. With explicit owner cost approval for hotspot re-reads:

```bash
uv run akshara verify-hotspots <book_id> --verify-id <verify_id> --cost-ceiling-usd <cap>
uv run akshara record-rereads <book_id> --verify-id <verify_id>
```

Inspect flagged items on scan crops: place verified reading slips in `books/<book_id>/corrections/canonical.json` (or `uv run akshara intake <book_id> --proposal <path>` / `uv run akshara signoff-page <book_id> --pages <spec> --reviewer <name>`), and record printer-faithful spellings in `books/<book_id>/scan_checks/<date>.json` + `uv run akshara record-scan-checks <book_id> --file <path>`. Recompile and verify:

```bash
uv run akshara compile <book_id>
uv run akshara validate-edition --all --strict-shelf
uv run akshara doctor
```

Report the Book Passport (`workspace/builds/passports/<book_id>.html`), spend vs. estimate, and open hotspots to the owner for sign-off: **`SHIP`**, **`HOLD`**, or **`QUARANTINE_FOR_LOOP_2`**.
