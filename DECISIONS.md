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
