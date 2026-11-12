# Akshara: Manifesto, Philosophy, and Architectural Evolution

## 1. Origin & Conviction: Why Akshara Exists ("Project Gutenberg for India")

Akshara was born from a visceral, long-standing civilizational frustration — a genuine nausea at the apathy and indifference shown toward India's written, literary, historical, and cultural heritage. For all our loud public boasts and chants about being an ancient civilization and all that we claim to have achieved, the fact that India still lacks its own **Project Gutenberg** — on par with Standard Ebooks or mature national digital libraries — is an indictment of our priorities. While Western nations with far younger printed traditions built thriving, meticulously proofread public-domain digital commons, thousands of foundational Indian volumes—gazetteers, famine commission reports, land-revenue settlements, philological treatises, epigraphic corpora, Sanskrit and Persian translations (such as Sachau's *Al-Biruni's India*), vernacular histories, proverb collections, and political economy classics—remained trapped in crooked, blot-compressed scans scattered across the Internet Archive or digitized primarily by Western university libraries (California, Cornell, Toronto, Harvard, Oxford, Wellcome).

There was no institutional backing behind Akshara, no university lab, no grant, no patrons writing checks, and no army of paid keyboarders — just one person with zero external resources deciding that waiting for institutions to care was pointless, and that *doing something* out of pocket was better than watching this heritage rot in unreadable scans.

Doing something at archival scale became possible for a solo citizen only when **Vision-Language Models (VLMs)** crossed a threshold of genuine visual reading ability. Traditional OCR routinely collapsed on 19th-century Indian print — mangling degraded lead type, ligatures, footnotes, colonial tables, and mixed Romanization schemes (Geneva IAST, Hunterian acutes/circumflexes, Indo-Persian dots, and un-diacritized Sanskritized English). Frontier VLMs opened a realistic path to extract and publish clean, world-class English and polyglot Romanized public-domain editions first, while laying the compiler foundations to tackle primary Indic-script volumes (`C4`) as multimodal script accuracy matures.

Because historical book digitization is an endless long tail where **no two books share the same layout, font, transliteration convention, or marginal apparatus**, this sixth-generation clean-slate architecture (`akshara_new`) is explicitly designed to be **the last rebuild** — advancing strictly through generalizable compiler invariants rather than brittle book-specific hacks.

That solo, out-of-pocket reality — paired with an uncompromising commitment to **100% diplomatic archival fidelity** and world-class craft on par with **Project Gutenberg, Standard Ebooks, and Wikisource** — defines Akshara's governing axioms:
- **100% Archival Fidelity Is Non-Negotiable**: Every historical spelling (`shew`, `connexion`, `twentynine`, and even original compositor errata like `treament`), every 19th-century Hunterian/Orientalist or Geneva IAST diacritic (`Rájputána` vs `Rājputāna`, `ṣūbahdār`, `ʿAin-i-Akbarī`), every lexical ligature (`æ`, `œ`, `ſ`), every Indic/Perso-Arabic glyph, every tabular digit, and every authentic printing quirk (such as an unnumbered footnote where lead type dropped out) must be preserved faithfully from the physical scan — cleanly stripped of running page headers and scanner detritus, yet never silently modernized, ASCII-folded, or "cleaned up".
- **Zero Hacks, Generalizable Compiler Architecture**: Every edge case encountered on a difficult book (shoulder marginalia and locus markers, two-up footnotes, sideways broadsides, epigraphic verse, mixed fractions) must be solved as a clean, reusable structural representation in `BlockIR` / `BookAST` and deterministic validators — never as book-ID special cases or brittle regex patches.
- **Maximum VLM Leverage ("VLMs Replace the Army")**: Because one solo operator cannot rely on an institutional army of human proofreaders, Vision-Language Models must carry the **maximum possible reading, cross-checking, and verification load at peak visual resolution (`1:1` JP2 camera pixels + `MEDIA_RESOLUTION_ULTRA_HIGH`)**:
  - **Gemini Flash** (`gemini-3.8-flash` + Batch API 50% discount + Explicit Context Caching) handles the ~95% bulk pages at `$0.80–$2.00` per full book without sacrificing fidelity.
  - **Targeted multi-pass VLM verification** (450-DPI isolated crops, 2-Page Continuation Arbiters, whole-book `book_map` glossaries, and surgical `gemini-4-argon` / zoomed re-reads on the ~2–8% of validator-flagged pages) resolves VLM slips automatically before any human sees them — reducing solo review from weeks to minutes per book while keeping distributed community proofreading (`proof.akshara.ink`) as a progressive multiplier rather than a bottleneck.
- **Akshara (`akshara.ink`) exists to liberate those books into living, scholarly-grade digital editions** — curated systematically through `akshara_radar`, readable on the web with instant page-scan verification, typeset as clean EPUB 3, Archival PDF, Scholarly Markdown, and TEI P5 XML volumes, exported as structured machine-readable datasets where the underlying works carry historical statistics, and sustained over time by an open community of readers and proofreaders.

---

## 2. Hard-Won Failure Modes That Shaped the Compiler

Across multiple repository iterations and **444+ paid runs**, expensive trial-and-error proved that **brittle regex heuristics fail on historical print**, while **purely deterministic rules always carry sharp trade-offs** unless paired with structured visual observations. Every design choice in `akshara_new` addresses recurring real-world failure patterns:

1. **Historical Orthography, Diacritics & Polyglot Scripts**:
   - Preserving exact period English spellings (`shew`, `connexion`, `Mahomedan`, `ryotwar`), Sanskritized terminology, and both Geneva IAST (`ā`, `ī`, `ū`, `ṛ`, `ṣ`, `ṇ`) and 19th-century Hunterian/Jonesian/Orientalist Romanization (`Rájputána`, `Kâshmîr`, `ġazal`, `ḫān`, `żamīndār`, `ʿAin-i-Akbarī`) without silent LLM modernization or ASCII-folding.
   - Handling inline and multi-script passages across **Devanagari (Sanskrit/Hindi), Kannada, Tamil, Telugu, Bengali, Malayalam, Gujarati, Gurmukhi, and Perso-Arabic (Urdu, Farsi/Persian, Arabic)** without false garble flags or script-slip corruption.
2. **Split, Grouped & Orphaned Footnotes + Section Placement**:
   - Period histories and economic tracts print 6-point footnotes keyed by restarting typographic symbols (`*`, `†`, `‡`, `§`, `‖`, `¶`), bare cap-height `*` markers in prose/tables, grouped multi-symbol notes (`*, †, ‡`), and long notes that spill across two or three physical pages without repeating a marker on page *N+1*.
   - Linking inline callouts reliably, placing assembled notes cleanly at the end of true logical chapters/sections (not fragmented micro-headings), and giving any genuinely unlinked/orphaned footnote an explicit `[Unlinked note, p. N]` marker rather than letting it float anchorless or inventing fake sequential numbers.
3. **Plates, Maps, Engravings & Contributor-Ready Image Placeholders**:
   - Distinguishing real engravings, fold-out maps, charts, and plates from tiny printer ornaments or library stamps, attaching captions printed either above or below the plate, and emitting explicit parenthetical/bracketed placeholders with the plate/illustration title and printed page number (e.g. `[Illustration / Plate: <Title> (p. <folio>, scan leaf <N>)]`) so future contributors can seamlessly supply or upgrade high-resolution plate images.
4. **Page-Turn Joining, Running Headers & Inline Formatting**:
   - Preventing running headers (`FAMINES IN INDIA. 45`) or binder gathering signatures (`B 2`, `G`) from leaking into cross-page paragraph joins, preserving inline italics (`<i>`), small-caps (`<sc>`), and superscripts (`<sup>`) without asking LLMs for fragile character offsets, and healing soft end-of-line word splits without erasing genuine compound hyphens.
5. **Colonial Statistical Tables & Physical Scan Traps**:
   - Handling pre-decimal `Rs. a. p.` (`1:16:12`) and `£ s. d.` (`1:20:12`) columns, Indian lakh/crore groupings (`1,88,175`), leader-dot statements, sideways broadsides, and **autoregressive table-total self-reconciliation** (where models rewrite printed totals to match a misread addend).
   - Rebuilding Archive.org PDFs from raw `_jp2.zip` camera scans to eliminate MRC foreground blots, and blocking tissue-guard bleed-through hallucinations and university library flyleaf bookplates.

---

## 3. Evolution Across Six Generations

Akshara's architecture was not designed in an armchair; every boundary reflects expensive contact with real books:

- **Generations v1–v4 (Early Experiments)**: Single-pass OCR cleanup and chunked LLM Markdown prompts. Fast to prototype, impossible to trust: pages silently vanished when API calls truncated, footnotes detached from anchors, and re-running a prompt overwrote manual fixes.
- **Generation v5 (`akshara_rebuild`)**: Reframed digitization as an **evidence-backed archival compiler** (*"Models produce evidence -> Typed IR carries truth -> Validators decide trust -> Renderers produce outputs"*). Across **444 live runs, 39 historical books, and `$181.11` of tracked API spend**, `akshara_rebuild` proved core breakthroughs: Archive.org JP2 de-blotting, subtotal-collapsing table arithmetic, Unicode script/garble validators, corpus-attested line-wrap dehyphenation, and high-craft EPUB/Web output.
  - *Why `akshara_rebuild` hit a ceiling*: As model workarounds accumulated, the repo ballooned to **246 Python modules, 127 CLI scripts, and 59 JSON schemas**. Its VLM wire schema forced models to emit 14 compiler-state fields per block plus 0-based Unicode codepoint offsets (`start`, `end`) for italics/superscripts — wasting ~50% of output tokens and needing 528 lines of offset-repair heuristics. Human corrections and proof state lived inside ephemeral `workspace/runs/<book>/<run_id>/` directories, Web Markdown and EPUB 3 assembled books through diverging code paths, cross-page split footnotes had zero automated linking, and concurrency (`max_workers`) turned off whenever `--cost-ceiling-usd` was enabled.
- **Generation v6 (`akshara_new` — This Repository)**: A clean-slate distillation (41 focused modules, 6 JSON schemas, 7 prompts, 1 unified 19-command `akshara` CLI) built specifically around **2026 frontier VLM capabilities** (`gemini-3.8-flash` primary + `gemini-3.6-flash` fast fallback + `gemini-3.5-flash-lite` C1 prose + `gemini-4-argon` / `gemini-4-carbon` surgical table adjudication, Gemini Batch API 50% discount, Explicit Context Caching, `[L01]` scanline-token anti-recitation, Lean Observation Wire Schema, Selective 2-Page Continuation Arbiter, Unified `BookAST` with Web/EPUB 3/PDF/Markdown/TEI P5 XML, Dual-Layer Diplomatic & Tidy Datasets with `datapackage.json`, thematic Collection presets starting with **Indian Economic History**, and zero-storage Internet Archive Two-Round `P1 -> P2` distributed proofreading).

---

## 4. Publishing Philosophy: Honest Provenance Tiers & Progressive Community Certification

Holding back a 500-page historical volume indefinitely because 14 table cells or 6 faded footnotes remain uncertain defeats the mission of public access. Pretending machine output is infallible — or labeling a machine-audited edition as human-proofread — betrays scholarly trust.

Akshara resolves this tension with **transparent four-tier provenance** (`blocked` < `community` < `scan_audited` < `source_certified`) and **page-scan co-presence**:

1. **Tier 1 — `Community Edition` (Machine-Transcribed, Validator-Gated, Open for Proofing)**:
   - Published as soon as deterministic structural, compilation, and integrity gates pass (`critical_findings == 0`, zero missing pages, Rubric $\ge 70 / 100$, linked apparatus, and every printed `[p. N]` folio anchored directly to its source scan).
   - Uncertain passages (`<unclear>`) and validator-flagged cells are preserved visibly rather than hidden, and every chapter links directly to `proof.akshara.ink` so any reader can inspect the original scan in one click and submit an atomic GitHub PR correction.
2. **Tier 2 — `Scan-Audited Edition` (100% Hotspot-Resolved & Scan-Audited)**:
   - Promoted once Rubric reaches $\ge 96 / 100$ (`0` open hotspots) and 100% of extracted pages have been audited against source scans by surgical 450-DPI VLM / solo-operator review, honestly distinguishing rigorous solo/machine scan-auditing from multi-person human proofreading.
3. **Tier 3 — `Source-Certified Edition` (Human-Adjudicated via Two-Round `P1 -> P2`)**:
   - Reserved exclusively for volumes where 100% of extracted pages progress through independent Two-Round human proofreading (`p1_proofed` -> `verified` with two distinct human reviewers `P1 != P2`, preserving volunteer credit) recorded in `books/<book_id>/proof_ledger.json` against exact `source_page_sha256` and `page_text_sha256`.

Machine intelligence gets a difficult historical book 98.5–99.8% of the way there for `$1–$3`; surgical VLM verification and honest provenance make solo publication trustworthy on day one, while frictionless distributed community proofreading carries the library across the final mile without ever blocking discovery.
