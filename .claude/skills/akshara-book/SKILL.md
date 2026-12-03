---
name: akshara-book
description: Run Loop 1 book digitization from discovery and source ingest through Batch extraction, Book Passport sign-off, and proofing without touching pipeline code. Use when asked to add, fetch, extract, compile, or sign off a new book or Loop 1 pack.
---

# Akshara Book (Loop 1)

Operating rules live in `AGENTS.md` §§B–E and `DECISIONS.md` (`D28`–`D30`, `D46`, `D61`, `D83`, `D89`–`D91`). Read live defaults from `AGENTS.md` §D7 and `CATALOG_STATUS.md` rather than assuming static model names.

## Strict Loop 1 Firewall (`AGENTS.md` §D5, `D83`)
Touch only `books/<book_id>/` (`book.toml`, `scan_record.json`, `corrections/`, `human_pages/`, `scan_checks/`, `chapter_map.json`, `dossier.md`, `proof_ledger.json`) and `docs/LAB_NOTEBOOK.md` — never `src/akshara/`, `prompts/`, or `schemas/`. Preserve **100% diplomatic fidelity (`D4`, `D60`)**: never modernize authentic spelling or printer errata (log confirmed scan errata in `scan_checks/`, never write human `page_signoffs` by machine). If a systemic pipeline defect blocks a book, verdict it `QUARANTINE_FOR_LOOP_2` and hand evidence to `akshara-change`.

## 1. Rights, Registration & Source Fetch (`$0.00`)
1. Confirm worldwide public-domain status and continuous-tone `_jp2.zip` + `_scandata.xml` availability in `../akshara_radar/CATALOG_MASTER.md` or `../akshara_radar/data/akshara_catalog.json` (avoid bitonal DLI/Google scans unless approved with a `D23` figures canary).
2. Run `uv run akshara books <query> --all` to confirm the title is not already registered.
3. Initialize, set `reader_profile` + one-line rationale in `book.toml` (`AGENTS.md` §D7), and fetch after owner approval for network download:
   ```bash
   uv run akshara init-book <book_id> --title "<title>" --author "<author>" --year <YYYY> \
     --collection <collection> --archive-id <ia_id>
   uv run akshara fetch-archive <book_id>
   uv run akshara fetch-scan-record <book_id>
   uv run akshara triage-pdf sources/<book_id>.originals.pdf
   ```

## 2. Stratified Canary & Batch Extraction (Owner Cost Approval Required)
State exact dollar estimates and `--cost-ceiling-usd` caps (`AGENTS.md` §B6) and wait for owner approval before every paid run:
```bash
# ~10 stratified content pages (front matter, accents, footnotes, tables, index)
uv run akshara extract <book_id> --kind experiment --run-id <canary_id> \
  --pages <p1,p2,...> --cost-ceiling-usd <cap>

# Full canonical Batch run & compile (prefix heavy local steps with OMP_NUM_THREADS=2 RAYON_NUM_THREADS=2 nice -n 10)
uv run akshara extract <book_id> --kind canonical --run-id <run_id> --batch --cost-ceiling-usd <cap>
uv run akshara compile <book_id> --run-id <run_id> --set-active
```
For simplified transliteration or dense tables (`D28`), compare a second reader on the canary in `--kind experiment` before full Batch spend. Log spend and metrics in `docs/LAB_NOTEBOOK.md`.

## 3. Visual Sign-Off & Proofing
Generate `$0.00` visual sign-off artifacts (`passport`, `review-sheets`, and `review-plates` if rotated plates exist):
```bash
uv run akshara passport <book_id>
uv run akshara review-sheets <book_id>
```
- **Do not mistake `rubric == 100.0` for verified accuracy:** a `100.0` score with `human_proof_coverage == 0.0` means only `0` open automated flags (`machine_checked`), not `source_certified`.
- With owner cost approval, run bounded `uv run akshara verify-hotspots <book_id> --verify-id <id> --cost-ceiling-usd <cap>` + `uv run akshara record-rereads <book_id> --verify-id <id>`.
- Inspect flagged items on 300-DPI scan crops (`uv run python .claude/skills/akshara-audit/render_page.py <book_id> <pdf_page> --crop x0,y0,x1,y1 --dpi 300`). Record confirmed reading slips in `books/<book_id>/corrections/canonical.json` (`akshara intake`) and authentic printer errata in `books/<book_id>/scan_checks/<date>.json` (`akshara record-scan-checks`).
- Recompile and verify sequentially: `akshara compile <book_id>`, `akshara validate-edition --all --strict-shelf`, `akshara doctor`.
- Report the Book Passport (`workspace/builds/passports/<book_id>.html`), spend vs. estimate, proofing coverage, and open hotspots with a clear verdict: **`SHIP`**, **`HOLD`**, or **`QUARANTINE_FOR_LOOP_2`**.
