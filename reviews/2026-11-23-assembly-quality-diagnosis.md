# Assembly quality diagnosis (2026-11-23)

Reviewed up to: `47e1324` (Wave 3), all 66 compiled editions in `library/`.
Reviewers: Claude (Opus 5.5) and Gemini, given the same prompt independently; Claude then checked
both analyses against the books. Every count below was re-run against the data, and every defect
named by page was looked at on the page scan, not only in the extracted text. Spend: $0.

## In plain words

Reading the page is no longer the weak point (about 0.3–0.6% character error on the 54-page hard
exam). Putting the pages together into a book is. The quality score does not see assembly mistakes:
books rated 100.0 still have footnotes cut in half, paragraphs split at page turns, and literal
`\n` characters on screen. The post-assembly audit (`akshara audit-book`, D49) cannot see them
either, because it only looks where an existing rule has already raised a flag. Each new audit
finds new problems because nothing measures assembly against a known-correct answer.

## Confirmed defects (by class)

¹ Corrected 2026-11-23 after the adversarial review: the first figures (157 on web pages, 288 in `book_ast.json`, "12 books") counted escaped `\n` inside editorial report strings as well as reader-facing text. Status of every class after the fixes is in DECISIONS.md D53.

| Class | Scale today | Example (checked on the scan) | Seen by score / D49? |
|---|---|---|---|
| Footnote continuation typed as body and spliced into the main text | 21 high-confidence cases in 12 books (lowercase starts only; true total higher) | *Early Travels* pp. 25–26 (printed 3–4): note 2 stops at "anxious to"; its rest is glued into the body as "From start for home." p. 53: note 5's rest fused into the line "I came to Bacola; the king Arakan (Fitch's 'Recon')…" | No / No |
| Paragraph split at a page turn or plate | 528 paragraphs start lowercase in 48 books (some legitimate, e.g. key tables, letter closings) | Beveridge *Comprehensive History* (100.0): "…he was only in his ¶ fourteenth year" | No / Only next to margin notes and plates |
| Text silently deleted by a correction that re-anchored to the wrong block | 1 of 1,626 corrections | Dutt *Famines and Land Assessments* p. 25: whole opening paragraph dropped by a `drop_residue` whose 1-character anchor `"3"` fell through to the paragraph | No / No |
| Literal `\n` shown to readers (model wrote an escaped newline) | 171 in the extracted text of 6 books (*Journey from Madras* I–III, *Rig-Veda*, *Comprehensive History* II, *Gazetteer* I)¹ | *Journey from Madras* II: "Different me-\nthods of cul-\ntivation." *Rig-Veda* (100.0) | No / No |
| Back-of-book notes never linked to their callouts | 57 dead callouts, 1 book; about 19 more scattered | Loveday *Indian Famines*: "Notes to Chapter I" in Appendix B | No / No |
| Margin note dropped (never attached to any node) | 2 | *Musalmans and Money-Lenders* p. 105; *Journey from Madras* III p. 522 | No / No |
| Two-column footnotes read across instead of down | Several in *Early History of India* | p. 237: "con- Tāranāth, p. 48). fused Tibetan traditions" | Partly / No |

Checked and found correct (false alarms worth remembering): stitched two-page tables keep all their
numbers in `book_ast.json` and the CSVs; repeated shoulder notes printed on both pages are faithful;
two "footnote in body" cases were deliberate scan-checked corrections; the *Religion of the Veda*
`drop_residue` correctly removes a duplicate rescanned leaf.

## What each reviewer got right and wrong

**Gemini — right:** footnote continuations leaking into the body is the class behind the owner's
report, and it found the exact pages (*Early Travels* pp. 25–26, 52–53); severed paragraphs are a
large class; D49 only sees what rules flag; reading accuracy figures and the rejected-lever results
quoted from `docs/EXPERIMENTS.md` are accurate; Gemini loads skills from `~/.gemini/config/skills`.

**Gemini — wrong:** called the book "Book 55" (row 55 is *The People of India*, whose pp. 25–26 and
52–53 are clean); "better than traditional OCR" stated as confirmed though never measured; "0
regressions" is D49 grading itself; missed the deleted paragraph, the literal `\n`, the unlinked
endnotes and the dropped margin notes; its fix keeps the audit rule-triggered, so the next unflagged
class will slip through the same way; time estimates were unrealistic.

**Claude — right:** the deleted paragraph and its root cause; literal `\n`; dead endnote callouts;
dropped margin notes; the quality score measures "no known problems", not accuracy; corpus replay
measures change, not correctness; D49's digest is pre-filtered.

**Claude — wrong:** first concluded "no footnote leaks" because the check trusted the extractor's
block types and could not see a footnote typed as body; first counts of dead callouts (4,383) and
missing blocks (3,128) were mostly the checker's own noise (superscript abbreviations, fractions,
stitched tables, link markers) until each was inspected; first reported a duplicated margin note
that is printed twice in the original; could not find the owner's page and said so rather than
guessing, but should have searched by defect class sooner. Later the same day an adversarial
reviewer (a fresh Claude subagent) found three more mistakes in Claude's own fixes, all since corrected:
the short-anchor fix closed only the fallback path, not the block-id path; a page sign-off (Gazetteer I
p. 568) was re-hashed over new content without new evidence; and the escaped-newline figures above were
overstated. The escaped-newline decoder also would have corrupted some TeX commands inside formulas.

**Lesson for both:** a detector's output is a list of suspects, not findings. Nothing is a defect
until it is seen in the published output and on the scan. Both reviewers' wrong claims came from
skipping that step.

## Recommended order of work

1. Always-true checks at build time, $0: every extracted block ends up in exactly one place or on
   an explicit drop list; every callout links to a note and every note to a callout; no escaped
   control sequences in text; a destructive correction may only remove text it quotes.
2. Read-only detectors for the two big classes (truncated footnote followed by lowercase body near
   the foot of the next page; paragraph ending mid-sentence followed by a lowercase paragraph).
3. An assembly answer key: about 40 hard spreads across about 12 books, hand-confirmed once, scored
   for dropped text, misplaced text, joins, note links and headings. Assembler and audit changes are
   judged against it.
4. Make the fresh-eyes pass actually fresh: sweep every page (scan beside the assembled page),
   findings only, from a fixed defect list; fixes go through the existing D49 gates. Measure its
   catch rate first on pages with planted defects. Paid; needs the owner's approval.
5. Engine fixes only for classes seen in three or more books and proven on the answer key;
   everything else as per-book corrections checked on the scan.
