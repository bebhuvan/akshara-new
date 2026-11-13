# Decisions

Numbered and append-only. Never edit or delete an old entry; if a decision is reversed, add a new
entry that says which one it replaces and why. Each entry: what was decided, why, and what was
rejected.

## D1 — Keep the generation-6 design; no seventh rewrite (2026-11-13)

**Decided:** Keep the current architecture (immutable scans, models report only what they see, one
assembled `BookAST` feeds every format, corrections in `books/<id>/` survive re-runs). Stop adding
features and formats. Every hard-won lesson becomes a fixed exam page with a known answer, and no
engine change or model swap lands unless the exam score holds or improves.

**Why:** An outside review found the design sound; the problems are honesty of labels, missing
measurement and missing guardrails, none of which needs a rewrite. Six previous generations were
lost to rewrites.

**Rejected:** Rebuilding from scratch; porting the old repo's code wholesale (it collapsed at 382
files); adding more output formats before accuracy is measured.

## D2 — Licences: MIT for code, CC0 for transcribed texts (2026-11-13)

**Decided:** `LICENSE` puts the code under MIT and dedicates the transcriptions and datasets to the
public domain (CC0 1.0), which is what the published `datapackage.json` already declared.

**Why:** The books are public domain; adding a restrictive licence to faithful transcriptions would
work against the project's purpose. MIT is the simplest permissive code licence.

**Rejected:** CC BY 4.0 for texts (attribution requirements on public-domain text are a burden for
re-users and arguably not enforceable); Apache-2.0 for code (more ceremony, no benefit here).

## D3 — `DECISIONS.md` is allowed by the markdown cap (2026-11-13)

**Decided:** AGENTS.md rule 8 and `akshara doctor` now allow `DECISIONS.md` at the repo root.

**Why:** Decisions need one durable, append-only home so they are not re-argued every session.

**Rejected:** Putting decisions inside `docs/BUILD_PLAN.md` (it is rewritten as status changes, so
history would be lost).

## D4 — Proof labels need evidence; the reviewer's name decides nothing (2026-11-13)

**Decided:** Every page record in `books/*/proof_ledger.json` now carries a positive
`signoff_method`:
- `human`: came in through a community proposal file; `attestation` stores that file's sha256, so
  the claim traces to a reviewable file merged through a pull request.
- `machine_reread`: a `verify-hotspots` run re-read flagged passages on that page at high zoom;
  `evidence` stores the run, the blocks read, and the sha256 of the verification file. Only counts
  for the extraction run it was made on.
- `legacy_unevidenced`: old stamps with no evidence behind them, kept verbatim in `legacy_stamp`
  and counting for nothing.

Automated proposals carry `generated_by` and are refused if they carry page sign-offs. The tier
`scan_audited` is renamed `machine_checked` ("Machine-Checked Edition") and means only "no open
validator hotspots". Every edition prints one plain sentence such as "Machine-checked; 26 of 92
pages had flagged passages re-read against the scan; no pages yet checked by a person."
`source_certified` needs every page verified by two different people. Validator warnings are
silenced only on pages a person signed off, or on the exact blocks a machine re-read confirmed.

The 2026-11-12 stamps (298 records over 7 books, most books stamped within about a second under
invented names such as `archival-editor-audit`) were reclassified `legacy_unevidenced`, and the
eight real `surgical-verify-v1` runs were recorded as `machine_reread` evidence (137 pages). Result:
Periplus (98) and From Akbar to Aurangzeb (96, one open table hotspot) are now Community Editions,
because the stamps had been hiding a diacritic-drift and a table-total warning.

**Why:** A substring denylist (`_AUTOMATED_REVIEWER_RE`) treated any unknown name as a person, so
an agent could create "human" sign-offs by choosing a name. Labels shown to readers must say what
actually happened, or the project's credibility (and later community proofreading) collapses.

**Rejected:** Deleting the old stamps (loses history); keeping the denylist and adding names (a new
name always slips through); requiring a whole-page machine re-read for "machine-checked"
(`verify-hotspots` re-reads flagged passages, not whole pages, so the count is stated instead of
implied); a timestamp-based bulk detector (a real proofreader's multi-page proposal is ingested in
one go, so it would flag honest work).
