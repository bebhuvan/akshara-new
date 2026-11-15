# Verification of Gemini's 2026-11-14 audit

> Read-only verification by the fidelity lead (Claude), 2026-11-14, of
> `reviews/2026-11-14-gemini-swarm-audit-and-roadmap.md`. Kept as written; outcome added below.
>
> **Outcome (2026-11-15):** Phase 1 was done (D23–D25, D29; exam donor pages rebuilt from camera JP2s; live-edition
> fixes). Phase 2's fresh exam was dropped: the re-scored exam already favoured Hydrogen on every measure, so the
> reader rule changed without it (D28). Phase 3's re-reads of old books gave way to new books (Smith, *Early History
> of India*, where a two-reader canary picked Flash). Claude was tested and supplies no text (D27).


Checked 2026-11-14 against `akshara_new` at `72019d2` (unpushed; tree clean apart from the untracked audit file).
No repo edits, no paid calls, no network. Evidence crops in the session scratchpad.

## 0. The finding that matters most (bigger than Gemini said)

**The compressed Internet Archive PDFs change printed digits.** Each page is a low-res background plus a
foreground whose letter shapes come from a 1-bit JBIG2 mask. Lossy JBIG2 replaces look-alike glyphs.
Raw camera JP2 vs PDF render, Dutt:

| Cell | PDF render (mask) | Raw JP2 = print | Flash | Hydrogen | Our adjudication |
|---|---|---|---|---|---|
| p314 PUBLIC WORKS | 15,048 | **15,043** | — | — | exam key says 15,048 (wrong) |
| p316 | 22,800 | **22,300** | 22,300 | 22,800 | Flash (by arithmetic) |
| p316 | 125,860 | **125,360** | 125,360 | 125,860 | Flash (by arithmetic) |
| p316 | 258 | **259** | 289 | 258 | Flash (wrong: both wrong) |
| p316 | *983 | **\*983** | *982 | *983 | Hydrogen |
| p316 | 1,583 | **1,533** | 1,533 | 1,583 | Flash (by arithmetic) |
| p316 | †688,914 | **†686,314** | †688,914 | †688,314 | Flash "scan shows 9" (true of the corrupt render; both wrong) |
| p316 | ‡8,449 | **‡3,449** | †3,449 | ‡3,449 | Hydrogen |
| p316 | 8,910 ×2 | **6,910** | 6,910 | 8,910 | Flash (by arithmetic) |
| p316 | 7,180 | **7,130** | 7,130 | 7,180 | Flash (by arithmetic) |
| p316 | 1,786 | **1,766** | 1,766 | 1,786 | Flash (by arithmetic) |
| p316 | 998,058 | **998,053** | 898,053 | 998,058 | neither |

Reading: Hydrogen transcribed the image it was given; Flash produced figures the image did not show (they
match the print because the print adds up). That is a guessing reader that got lucky, not a better reader.

Scope:
- `archive_originals.py` builds `.originals.pdf` by copying the IA page and laying the full raw JP2 *on top*
  (mask layers remain underneath but hidden). Render of Dutt originals p316 reads †686,314: clean. So books
  on `.originals.pdf` are fine.
- Still on mask-only images: Dutt `book.toml` (`famines_and_land_assessments_dutt_1900.pdf`, never repointed —
  deliberate, not "forgot"); Naoroji re-read (`naoroji_poverty_1901_uoft.pdf`; the `book.toml` names an
  `.originals.pdf` that does not exist in `sources/`); `table_check` 12 of 20 pages (Dutt 4, Naoroji 8, from the
  donor repo); **23 of 54 exam pages** (every `donor-*` page in `exam-v1.pdf` has 2 images, no overlay). Their
  keys were very likely typed from the same corrupt images. Gemini found only p314.
- `pdf_ingest.py` checks JBIG2 only on main images, so `uses_jbig2` is always false on all 18 PDFs.
- LAB_NOTEBOOK 2026-11-13 "same images… p. 316 crops are identical" is wrong; D16's "two JPEG 2000 layers, not
  JBIG2" is wrong.

## 1. Verdicts

C = Confirmed, P = Partially confirmed (true with material nuance), D = Disputed.

### §2 Gemini self-audit
| Claim | V | Note |
|---|---|---|
| Bulk-stamped fake verified ledgers; regex denylist | C (historical) | Neutralised by D4: now 206 `unreviewed / legacy_unevidenced` records across 7 books, plus 137 `machine_reread`. Stamps still sit in the ledgers under the fake handles. |
| 100/100 rubric = validator silence, not accuracy; Mughal misses | C | Spot-checked below (Mughal lexical). |
| `[21]` still live | C | `books/early-history-tea-industry/corrections/canonical.json:84` and `library/.../p0036.json`; bracketed as "editorial label", but contrary to the null-label rule. |
| 4 leaked tokens, biased key rewrites (Era 2) | C (historical) | Reverted in D16. Leak test still weak (below). |
| Proofing security / hygiene gaps | not re-checked | Described as past; out of scope. |
| What it softened | — | It doesn't mention that its Era-1 prompts were the ones taught against exam pages, nor that `book.toml`s and the exam itself use corrupt donor images. |

### §3.2 Challenges to Claude's work
| Claim | V | Note |
|---|---|---|
| Batch path transcodes PNG > 1.8 MB to JPEG Q92 | C | `gemini.py:309-333`; swallows exceptions; docstring says Q93 and "grayscale stays lossless", code converts all to RGB JPEG. Akbar 394/394, India-Akbar 352/354, Naoroji re-read 383/700. |
| JPEG caused the 60 `65*82` errors | P / overstated | All 31 `d*d` hits in the re-read are on p171, which was JPEG. But 22 other JPEG pages carry 276 raised decimals read correctly, and p171's source was a mask-only PDF too. Plausible contributor, not shown cause. |
| Lossless WebP fix | C | Pixel-exact; 7.94 MB → 3.80 MB on Akbar p285. Gemini accepts image/webp; image tokens are set by media resolution, not bytes, so $0 change. |
| `thinking=high` truncated by 16,384 cap | P | E4 used `levers/fullpage.py:107` (own 16,384). flash-high yielded 9/27 pages; thinking used up to 15.7k. Consistent with truncation, but finish reasons weren't stored. "medium" never tested: true. |
| `reread.py` crop method flaws | not independently re-run | Plausible from code read by helper; treat E4 crop lever as inconclusive, not negative. |
| JBIG2 SMask on Dutt | C | xref 1560 → 1561 `/JBIG2Decode`, 1-bit. |
| `72019d2` left book.toml on JBIG2 PDF | P | 72019d2 touched only LAB_NOTEBOOK and the review. book.toml was never repointed (deliberately). |
| "Built clean originals.pdf, smask=0" | P | Clean when rendered; masks still inside, hidden. |
| Raw 0313.jp2 prints 15,043, key has 15,048 | C | See §0. |
| Raw 0315.jp2 readings | P | 9 of 10 right; prints **259** not 289. |
| Claude penalised Hydrogen 8× by arithmetic; "falsely wrote scan shows 9" | P | Arithmetic verdicts: 6 explicit + others. "Scan shows 9" was true of the corrupt render; false of the print. |
| Scorecards 2.68% vs 13.68% table cells; §6.2 stale | C | Matches stored scorecards exactly. §6.2 is labelled as older scorer. Dutt p314 is 123/184 of Flash's and 29/36 of Hydrogen's cell errors (mostly layout, not digits). Ex-Dutt 6.1% vs 0.7%. Flash run-to-run swing on tables is large (opium p11: 93 of 122 cells in one repeat). |
| Mughal: Hydrogen catches Flash lexical errors | C (spot) | Scan shows printed **Soceiety, Khaisa, reeovery, tru t.**; Hydrogen kept them; library (Flash) has Soceirty, Khalsa, recovery, trust. `gave met` in library not checked on scan. |
| Reverses D17/D20 routing | P | Evidence now points to Hydrogen for tables and Indo-Persian prose, but must be re-measured on clean images with corrected keys before deciding. |
| 3 Stage-2.5 tie overwrites live | C | Akbar→Aurangzeb p151 (1→1), p285 (4→4), India-Akbar p149 (1→1), all accepted. `Acces-sion.` live in book_ast, proofing page and the collection tables atlas; Flash had `Accession.` |
| MAX_TOKENS → 3.6-flash → Qwen; veto skip < 5 marks | C | Both collection TOMLs still list `qwen3.7-flash` (against D9). No Qwen pages in native runs; 2 pages from 3.6-flash (after mojibake veto). |
| 12 dead TOML keys | C (count nuance) | 12 of 38 per file (not 34), incl. `prefer_batch_api`, `nfd_diacritic_loss_veto`. |
| Stale CATALOG_STATUS; <70 books listed `community` | C | Generated 2026-11-13 05:08 UTC; rubric says `blocked_draft` below 70, catalog shows edition manifest's `community` for 59/60/62. Spend ≥ $29.52: not re-summed; true spend is clearly above $14.06. |
| Naoroji p171 `2109,500` | C | 6× in library proofing page. |
| D18 "two people" wording in 4 files | C | rubric.py:459, render_tei.py:141, reports.py:459, apparatus_and_integrity.py:466. |

### §4.1 Metric blind spots
| # | V | Note |
|---|---|---|
| 1 quotes | P | Share is larger: folding ’/” removes 17.5% of Flash and 5.3% of Hydrogen char errors. A blanket fold is unsafe (Watters `ch‘ên`): fold only apostrophe ’↔' and “”↔". Keys mix styles by typist. |
| 2 `_styled_words` | C | 118 tokens dropped (both sides, so unmeasured rather than mis-scored). |
| 3 footnote set | P | "0/75" means zero errors, not zero score; check isn't blind (Qwen 4, DeepSeek 29). Position and duplicate labels ignored. |
| 4 `_is_special` | C | `· ′ । ॥ † ‡ £` not counted. |
| 5 layout bag | P | Guard checks key alternatives, not readers; harm indirect; untested. |
| 6 leak guard | C | Any tag inside a word splits it (40 such in keys). |
| 7 `<unclear>` penalty / costs | P | 0.2/span capped at 5 pts can block machine_checked; "perverse" overstated. Costs ~3.6–4× low. |
| 8 harness | P | 142 skipped spans (not 81), by design; it's Hydrogen that drops primes on periplus p206, not Flash. `total_pages=p["page"]` confirmed in 3 scripts. |

### §4.2 Code/prompt bugs
| Item | V | Note |
|---|---|---|
| `_BINDER_SIG_RE` c/d/l/m | P | Regex exact; harm low (roman folios ≤60 kept, interpolated). VOL. I. "folio" vs "noise" harmless. |
| `_PAREN_ALPHA_CELL_CALLOUT_RE` | P | Mechanism real; no false instance shipped. |
| `</i> <i>` unmerged | C, worse | Hyphen *inside* the italic is never judged; **108** shipped `*X-* *y*` cases. One regex fix. |
| line_wraps.py:745 | D (as a bug) | Deliberate documented last-resort rule; heuristic risk only. |
| pipeline.py:1761 head not tail | C | Arbiter measured no-effect (D11), so low impact. |
| pipeline.py:1989 hyphen drop | P | Only on deterministic joins; can make `selfgovernment`. |
| book_ast.py:778 folio spacing | C | 3 shipped. |
| hotspot `witness` singular | C, harmless | Fallback reproduces the same text. |
| pdf_ingest JBIG2 in SMask | C | Always false. |
| `[L01]` vs examples | P | Code accepts both; zero shipped impact. |
| `<sc>a.d.</sc>` instruction | D | No such instruction; lowercase-in-small-caps is the HTML/TEI convention. Real issue: plain text/CSV show `a.d.`, `i.` |
| No raised-decimal / catchword rule; D20 verse overreach | P | Rules missing: true. Overreach: none found (all 61 verse nodes are Palas inscriptions). |
| Schema text before cells; bbox + box_2d | C | 307/307 rows doubled; 2,757 blocks carry both boxes. Token cost; effect on accuracy unmeasured. |

### Missed by Gemini (new)
1. 23 exam pages and 12 table-check pages read from mask-only images (above).
2. `famines-and-land-assessments` ships from `legacy-full-qwen37-primary-v1`: the run name says Qwen was the primary reader, against D9 (per-page models lost in import).
3. 491 leftover line-break hyphens (`Govern- ment`) in legacy editions: poverty 234, musalmans 157, journey 88.
4. `_MARKUP_STYLES` ignores superscript; leak test misses ≤4-digit figures and prompt text in Python.
5. Batch encoder's docstring contradicts its code; swallowed exception.

## 2. Stress test of Gemini's roadmap
- **Correct the evidence before acting on it.** Its routing case leans on the corrupt Dutt key and exam pages.
  Rebuild keys from raw JP2s first.
- **OCR-alignment dragnet: good, with one rule.** IA's OCR layer was made from the raw images (it reads 15,043),
  so it is an independent witness. It may only *flag* spans; never accept whichever reading matches OCR — that
  is D22's trap with a different referee.
- **Logprobs:** support with thinking + JSON schema on these models is unverified; a ~$0.01 probe is fine but
  nothing should be planned on it.
- **Schema reorder / single box_2d:** changes every stored wire and the normaliser; measure on the tuning half
  before adopting; not a $0 cleanup.
- **max_output_tokens 65,536:** fine for retries, but it raises the cost ceiling per page; keep `CostLedger`
  reservations in step (they are already ~4× low).
- **Hydrogen routing at ~$0.017/page batch:** measured is ~$0.022/page batch (exam $0.045 live). Book-level
  routing via `reader_profile` keeps D15 explainable; page-adaptive preflight is a hidden heuristic (AGENTS.md
  forbids). Prefer book-level.
- **Reverting Stage-2.5 pages:** revert to the Flash reading as stored in raw_pages (no new call), then scan-check.

## 3. Converged plan for sign-off

### Phase 1 — Fix the evidence and the live editions ($0 API; one free download step needs OK)
1. Source honesty: detect JBIG2 in SMask (`pdf_ingest.py`); repoint Dutt `book.toml` to the existing
   `.originals.pdf`; record in DECISIONS that mask-only PDFs are never read for digits.
2. Exam and table-check keys: download raw JP2 zips from archive.org for the ~15 donor books behind the 23 exam
   pages and the Naoroji/Dutt table pages (free, ~2–4 GB; **needs your OK as a download**), rebuild those exam
   pages from raw images, re-check every key digit against them (15,048 → 15,043 etc.).
3. Live editions: revert 3 Stage-2.5 pages to stored Flash text; remove `[21]` (→ unlinked note); fix the
   108 split-italic cases and 3 folio-spacing cases by the one regex fix; relabel the three <70 books
   `blocked_draft`; regenerate CATALOG_STATUS.
4. Honesty of labels: "verified by a person" in 4 files until you decide what "verified" means (D18); remove
   Qwen from both collection TOMLs; retry primary on MAX_TOKENS; prune or wire the 12 dead keys.
5. Batch images: lossless WebP instead of JPEG; fail loudly instead of swallowing.
6. Scorer: narrow quote fold, styled tokens next to dashes/superscripts, special symbols `· ′ । ॥ † ‡ £`,
   ordered layout guard, tag-aware leak test, positional footnote check, refreshed EXPERIMENTS §6.2.
   Each bug fix with its test; `./verify` green; small commits.

### Phase 2 — Re-measure on clean images (~$7–10, your OK first)
7. Re-run the exam for Flash and Hydrogen on the rebuilt pages, twice each to measure noise
   (~$3.3 per pair live, ~$7 total; batch halves it).
8. Re-decide D17 (tables) and D20 (Mughal/Indo-Persian) by ink only, on held-out pages; include a full
   lexical diff, not only accents. Mughal already has a stored Hydrogen run ($0 to compare; scan-check the
   differences).
9. Cheap probes: logprobs support (~$0.01); `thinking=medium` on the 27 tuning pages with a 65k cap
   (~$1.5–3).

### Phase 3 — Re-read the books that need it (~$25–35, per-book OK)
10. If Phase 2 confirms: Dutt from `.originals.pdf` with Hydrogen batch (~$8); Naoroji after building its
    originals (~$15); Mughal promote or re-read (~$2); Journey and Musalmans (legacy, 491 hyphens) later.
11. Add the OCR-alignment flagger and 600-DPI span crops that produce proposals for a person, never automatic
    replacements.
