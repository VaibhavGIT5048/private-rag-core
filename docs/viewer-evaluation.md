# Citely — Office document preview: corrected scope & acceptance criteria

**Status: evaluation only.** No viewer integrated, no application behaviour
changed, no dependency added to the app, no Azure setting changed, nothing
committed, pushed or deployed. All experiments ran in a disposable directory
outside the repository. The only cloud calls were read-only Azure queries and
Azure Document Intelligence runs on **synthetic** fixtures.

**Evidence labels:** `TESTED` executed with assertions · `DOCUMENTED` read from
package types, code or cloud config, not executed · `UNVERIFIED` not established.

---

## 0. Environment, fixtures, versions

| | |
| --- | --- |
| OS / runtime | macOS 26.0.1 arm64 · Node v25.9.0 · Python 3.11.9 (repo `.venv`) |
| Browser | Chromium via Playwright 1.63.0, headless |
| Repo | `develop` @ `7825cfe`, working tree clean apart from this report |

| Fixture | Bytes | Exercises |
| --- | --- | --- |
| `sample.docx` | 39,646 | headings, table, image, header/footer, page break, Unicode, 300 paragraphs |
| `ambiguous.docx` | 37,965 | one sentence ×4 (3 paragraphs + 1 table cell), identical header/footer text |
| `sample.xlsx` | 139,488 | 3 sheets, merge `A8:C8`, uncached formula, date, 120-column sheet, 5,000-row sheet, chart |
| `merge_formula.xlsx` | 16,980 | 6 merges (horizontal, vertical, rectangular, 81-row, 61-row, row 700); formulas **without** cache |
| `merge_formula_cached.xlsx` | 22,998 | same workbook recalculated by LibreOffice → formulas **with** cache |
| `sample.pptx` | 37,968 | 12 slides, textbox, table, image, Unicode |
| `adversarial.pptx` | 30,976 | one sentence in **12 places**: 3 slides × (2 textboxes + 2 table cells) |

| Package | Version | Licence | Role |
| --- | --- | --- | --- |
| `docx-preview` | 0.4.1 | Apache-2.0 | DOCX viewer (browser) |
| SheetJS CE `xlsx` | 0.20.3 (cdn.sheetjs.com) | Apache-2.0 | XLSX parser (browser) |
| `ag-grid-community` | 36.2.0 | MIT | XLSX grid (browser) |
| `@aiden0z/pptx-renderer` | 1.3.0 | Apache-2.0 | PPTX viewer (browser) |
| `openpyxl` | 3.1.5 | MIT | **proposed** XLSX anchor extraction (backend) |
| `python-pptx` | 1.0.2 | MIT | **proposed** PPTX anchor extraction (backend) |

`openpyxl` and `python-pptx` are **not** in the backend `.venv` or any
requirements file today — adopting this design adds two backend dependencies.
Transitive audit (27 JS packages): all permissive; `mtx-decompressor` is MPL-2.0
and `jszip` is `MIT OR GPL-3.0` (elect MIT). `npm audit`: 0 vulnerabilities.

---

## 1. Corrections to the previous report

| Previous claim | Correction |
| --- | --- |
| AG Grid Community supplies "cell-range highlighting" and "saved selection" | Those were **custom code**. AG Grid's own range selection is **Enterprise** (§2.1). |
| "Zero licence warnings" proved no paid features | The validation module was not registered, so warnings collapsed to codes. Registering it shows `cellSelection` requires `ag-grid-enterprise`. The features actually used remain Community. |
| Merged cells render correctly | Geometry was right but **covered cells painted over the merge** and **tall merges vanished when scrolled into**. Both found and fixed (§2.3). |
| Highlighting reaches any cell | Failed at column 120 — **columns are virtualized too**. Fixed (§2.3). |
| Proposed anchors could be carried through ingestion | **The current pipeline destroys sheet, cell and slide identity** (§3). Anchors need a separate native parse. |
| Existing documents are "permanently unpreviewable" | **Wrong for modern documents.** Re-upload can be confirmed and attached without touching annotations (§6). |
| 5 GiB share quota is a hard blocker | **Wrong.** Production uses 5.13 MiB (≈0.1%) (§7.1). |
| One formula fixture characterised the cache hazard | Replaced by a 10-case matrix across two files (§2.4). |

---

## 2. XLSX

### 2.1 What AG Grid Community provides vs what is custom

| Capability | Provided by | Evidence |
| --- | --- | --- |
| Row virtualization | AG Grid Community | 5,000 rows → 29 rendered (`TESTED`) |
| Column virtualization | AG Grid Community | 120 columns → 10 header cells rendered (`TESTED`) |
| `colSpan` / `rowSpan` | AG Grid Community (`suppressRowTransform:true`) | no Enterprise message (`TESTED`) |
| Pinned row-number column, cell class rules, `ensureIndexVisible`, `ensureColumnVisible`, `redrawRows` | AG Grid Community | `TESTED` |
| **Sheet tabs** | **Custom** (buttons + `show3`) | — |
| **Spreadsheet column letters / row numbers** | **Custom** column defs | — |
| **Citation highlighting by sheet + A1 range** | **Custom** (`cellClassRules` + range logic) | — |
| **Merge-anchor normalisation** | **Custom** | — |
| **Manual range selection (mouse + keyboard)** | **Custom** | §2.2 |
| **Formula display rule** | **Custom** (`cellvalue.mjs`) | §2.4 |
| AG Grid range selection `cellSelection` | **Enterprise — not used** | see below |
| Integrated Charts | **Enterprise — not used** | `DOCUMENTED` |

The library's own validator, with `ValidationModule` registered (`TESTED`):

> `AG Grid: error #200 Unable to use cellSelection as CellSelectionModule is not
> registered. … import { CellSelectionModule } from 'ag-grid-enterprise';`

Also emitted: `error #239` — the Theming API and the legacy `ag-grid.css` file are
both loaded. Benign, but the integration must use one theming approach.

### 2.2 Manual range selection without Enterprise (`TESTED`, real input events)

| Interaction | Result |
| --- | --- |
| Mouse drag A2 → B5 (Playwright `mouse.down/move/up`) | 8 cells, anchor `Formulas!A2:B5` |
| Click A2 | 1 cell, `A2` |
| Shift+↓ ×3, Shift+→ | 8 cells, `A2:B5` |
| Plain ↓ | collapses to 1 cell, `B6` |
| Click inside vertical merge B5:B9 (row 7) | snaps to **`B5:B9`**, 1 cell |

Every serialised selection carries `{sheet, version, a1}`.
**Screenshot:** `docs/viewer-eval/shot-selection.png`.

### 2.3 Merged cells across virtualization (`TESTED`)

Three defects were found and fixed:

1. **Covered cells inflated the highlight** — citing `B100:B180` lit 20 cells, `C300:D360` lit 39. Fix: ranges normalise onto the merge anchor; covered cells are never painted.
2. **Covered cells painted over the merge.** Geometry was correct (`C12:D15` = 300×100 px) but `elementFromPoint` inside the merge returned the covered cells of row 14, not the merge. Fix: covered cells `visibility:hidden; pointer-events:none`; the merge anchor and its row raised above later rows.
3. **Columns are virtualized.** `Wide!DP59` highlighted 0 cells because only the row was scrolled into view. Fix: `ensureColumnVisible` as well as `ensureIndexVisible`.

A fourth issue is a genuine AG Grid row-spanning limit. A spanning cell exists only
while its **anchor row** is rendered. Scrolled to row 140 inside `B100:B180`, the
anchor row was unmounted and the merged column was **blank**. Fix: a per-sheet
`rowBuffer` equal to the tallest merge (capped at 400).

After all fixes, against `merge_formula.xlsx`:

| Merge | Shape | Size px | Citation highlights | Visible area owned by merge |
| --- | --- | --- | --- | --- |
| `B1:D1` | horizontal | 450×24 | 1 | 25/25 |
| `B5:B9` | vertical | 150×125 | 1 | 25/25 |
| `C12:D15` | rectangular | 300×100 | 1 | 25/25 |
| `B100:B180` | vertical, 81 rows | 150×2025 | 1 | 25/25 |
| `C300:D360` | rectangular, 61 rows | 300×1525 | 1 | 25/25 |
| `B700:D702` | deep in sheet | 450×75 | 1 | 25/25 |

Scrolled into the middle of a tall merge (rows 140, 175, 340): merge content
visible, anchor mounted. Highlight survives scroll recycling (1 → 0 off-screen → 1
on return, no re-apply).

**Cost of the `rowBuffer` fix, measured:** rendered rows on the Merges sheet rise
from **29 to 181**. A sheet with no tall merges keeps the default — the 5,000-row
sheet still renders **29**. Worst case with the 400 cap is ~820 rows. Scroll frame
rate under that load is `UNVERIFIED`.

**Scoping (`TESTED`):** a citation with a mismatched document version is refused
(`document version mismatch`); switching sheets leaves 0 highlighted cells on the
other sheet.

**Screenshot:** `docs/viewer-eval/shot-merges.png` (post-fix).

### 2.4 Formula cache — 10-case matrix (`TESTED`)

Parsed with `sheetStubs:true` (without it, an uncached formula cell is **absent**
and renders blank):

| Cell | Formula | Without cache | With cache (LibreOffice) |
| --- | --- | --- | --- |
| B3 | literal `0` | `t:n v:0` | `t:n v:0` |
| B8 | `=B2+B3` | `t:z v:0` | `t:n v:12345` |
| B9 | `=B3*0` | `t:z v:0` | `t:n v:0` ← **genuine zero** |
| B10 | `=1/0` | `t:z v:0` | `t:e w:#DIV/0!` |
| B11 | `=CONCATENATE("a","b")` | `t:z v:0` | `t:s v:ab` |

**The type `t` decides the display; `v === 0` is never inspected.**

| Type | Display |
| --- | --- |
| `z` with formula | `—`, tooltip "Formula =… has no cached result" |
| `e` | the error text (`#DIV/0!`), marked as an error |
| `n` `s` `b` `d` | `cell.w`, so **0 stays 0** |

All 10 cases pass (`test-formula.mjs`): literal and genuinely-computed zeros show
`0`; all four uncached formulas show `—`; the error is explicit.

**Charts:** not displayed. SheetJS CE does not render them; AG Grid charts are
Enterprise.

---

## 3. End-to-end: parser output → chunk → citation → viewer target

### 3.1 The current pipeline destroys structural identity (`TESTED`)

Both fixtures were run through the real approved path — `parse_document` →
`build_page_texts` → `chunk_documents` → `assign_page_offsets`:

| | `sample.xlsx` (3 sheets) | `sample.pptx` (12 slides) |
| --- | --- | --- |
| Pages produced | **1** | **1** |
| Chunks | 228 | **1** |
| Characters | 194,637 | 308 |
| Sheet / slide identity | **none** | **none** |
| Cell / shape identity | **none** | **none** |

Chunk metadata keys, identical for both: `chunk_id, chunk_size,
extraction_version, page, page_char_end, page_char_start, section, source,
total_pages`.

Further XLSX damage:
- the date `2026-03-31` becomes the serial number **`46112`**;
- the 120-column sheet is read **interleaved** — `col1, col27, col2, col28, col3, col29…` — so a chunk is not a contiguous cell range;
- sheet names appear only as ordinary text lines, indistinguishable from cell values.

**Conclusion:** XLSX and PPTX citation anchors **cannot be derived from Azure DI
output.** Mapping the existing chunks onto cells after the fact is not viable
given the column interleaving.

### 3.2 Corrected architecture: a native anchor pass at ingest

`pptx-renderer` cannot run in the backend — it requires a browser `DOMParser`
(`ReferenceError: DOMParser is not defined` under Node). The anchor pass therefore
uses Python parsers whose identifiers match what the JS viewers expose.

**XLSX — openpyxl (ingest) vs SheetJS (viewer)**, identity `(sheet_name,
sheet_index, range)`:

| Workbook | Units | Identity matches | Value agreement |
| --- | --- | --- | --- |
| `sample.xlsx` | 22,091 | 22,091 | 22,091 |
| `merge_formula_cached.xlsx` | 1,626 | 1,626 | 1,626 |
| **Total** | **23,717** | **23,717** | **23,717** |

**PPTX — python-pptx (ingest) vs pptx-renderer (viewer)**, identity
`(slide_index, cNvPr shape_id, row, col)`: **24/24 identity, 24/24 text.**

### 3.3 Full chain to an exact on-screen target (`TESTED`)

Each anchor was produced by the Python ingest pass, serialised and deserialised as
an API citation payload, then resolved in the browser viewer.

**XLSX → AG Grid** — every case highlights **exactly one** visible cell:

| Citation | Cell shown |
| --- | --- |
| merged `Summary!A8:C8` | `CITATION_TARGET_MERGED` |
| date `Summary!B5` | `2026-03-31` (not `46112`) |
| number `Summary!B2` | `1240000` |
| deep `Large!C5000` | `7500` |
| far column `Wide!DP59` (col 120) | `7080` |
| cached formula `Formulas!B8` | `12345` |
| cached zero `Formulas!B9` | `0` |
| cached error `Formulas!B10` | `#DIV/0!` |
| 81-row merge `Merges!B100:B180` | `VERT_MERGE_LONG` |

**PPTX → pptx-renderer**, on `adversarial.pptx` where the same sentence appears 12
times: **all 12 resolved to the correct node on the correct slide**, table-cell
targets resolved to the `<td>`, maximum overlay misalignment **0.02 px**.
A stale anchor (identity found, quote changed) is **rejected**; an unknown shape id
returns **not_found**.

**How PPTX resolution works.** The renderer exposes only `data-slide-index` in the
DOM — no shape id. Resolution is therefore: identity checked against the parsed
model → scoped to the slide element → table cell located structurally
(`table` → `tr[row]` → `td[col]`) → text shape located by model bounds, with
ambiguous positions rejected → overlay drawn from a DOM `Range` over exactly the
cited characters. No fork or private API was needed.

**Screenshot:** `docs/viewer-eval/shot-e2e-pptx-cell.png`.

---

## 4. DOCX

Validated against **real Azure DI output** (credentials present; synthetic files
only). Offsets drift progressively against the rendered DOM (+2, +22, +95
characters) despite 98.96% text similarity, so stored offsets are never replayed.
Azure DI collapses U+202F to a space; docx-preview keeps it, so both sides are
normalised before matching.

**Resolver** (`anchor.mjs`): find every candidate occurrence, score each by
surrounding context, return `resolved` only on a clear winner, else `ambiguous` or
`not_found`. Refined this round: a quote that is **unique in the target and at
least 20 characters** is accepted even when its neighbourhood differs (page
boundaries); short or repeated quotes still require context.

Safety suite after the refinement — **every unsafe case still rejected**:

| Case | Result |
| --- | --- |
| 4 identical occurrences, no context | ambiguous (tie) |
| 1-character context | ambiguous (tie) |
| context from another document | ambiguous (low confidence) |
| quote absent | not_found |
| correct context | resolved |
| unique quote | resolved |

**Viewer behaviour to design around:** docx-preview repeats the header and footer
at every page break; Azure DI emits each once. A header/footer citation resolves to
the copy whose context matches.

---

## 5. PPTX overlay geometry (`TESTED`)

Overlay boxes use `box-sizing:border-box`, so the box equals the text rect. An
earlier uniform "4 px error" was the border, not misalignment.

Each operation run in isolation from a fresh page:

| Operation | Overlay kept without redraw | Error after redraw |
| --- | --- | --- |
| scroll +180 / +600 | **yes**, 0.01 px | 0.01 px |
| slide switch | yes | 0.01 px |
| resize 760 / 1400 px | **no — cleared** | 0.01 px |
| zoom 150% / 60% | **no — cleared** | 0.01 px |

Overlays live inside the scroll container, so scrolling needs no work. Resize and
zoom make the viewer re-lay-out and clear them. **Fix, proven:** re-apply the
active citation from the viewer's `onRenderComplete` callback. With that hook and
**no manual redraw**, every resize and zoom restored the overlay at **0.01 px**
after exactly one automatic redraw.

Precision versus the built-in overlay: **11.6×** tighter for a table cell, **59×**
for a text range. Lazy loading keeps the renderer out of the initial load: entry
chunk **342 bytes**; PPTX chunk 372 KB gzip loaded on demand.

---

## 6. Existing annotations, recovery and re-upload

### 6.1 What exists today (`DOCUMENTED`)

- **No hash of original file bytes exists anywhere.** The only hashes in the
  backend are OTP codes, reset tokens, `context_sha256`, and the extraction
  fingerprint below. The `documents` table has never had a column added by
  migration. **Automatic matching by file hash is therefore impossible.**
- **Two generations of documents exist:**
  - **modern** — `pages.json` stores `extraction_version = "1:" + sha256(page_texts)[:20]`;
  - **legacy** — no `pages.json`; pages are synthesised from chunks with
    `"legacy-preview-" + sha256(...)`, which re-extraction can never reproduce.
- **The text pane's rule** (`lib/ranges.mjs:6-11`): a highlight is painted only
  if its `extraction_version` equals the page's **and** the text at its offsets
  equals its stored quote. Otherwise it appears in the notes list as unavailable.

### 6.2 Azure DI is deterministic (`TESTED`)

Three runs per format produced identical fingerprints:

```
sample.docx  1:754e964dbe70f930d7da  ×3
sample.xlsx  1:6989c4be89b604210c76  ×3
sample.pptx  1:fa532696ea400fc21c4f  ×3
```

Determinism across Azure model updates over months is `UNVERIFIED`.

### 6.3 Accurate recovery behaviour

| Document | Without original | After re-upload |
| --- | --- | --- |
| **Modern** | Extracted-text pane, unchanged. **Every existing annotation keeps painting exactly as today.** | Re-extract; if the fingerprint **equals** the stored one, attach the original to the **existing** `document_id`. Text-pane annotations stay valid; the viewer becomes available. |
| **Legacy** | Extracted-text pane, unchanged; annotations already shown as older-extraction. | No fingerprint to compare. Attach only on **explicit user confirmation**, or ingest as a new document. |
| Fingerprint **mismatch** | — | **Not** proof of a different file (model drift is possible). Never auto-attach or auto-reject; ask the user. |

**Re-upload must attach, not re-ingest.** `ingest()` mints a fresh
`document_id`, which would strand every annotation, chat turn and citation on the
old id. Recovery needs a dedicated attach operation that re-extracts, compares
fingerprints, stores the original in the existing document directory, and does
**not** touch Qdrant, chunks or annotations.

### 6.4 Migrating existing annotations into the viewer (`TESTED`)

Every line of the stored text was treated as an existing annotation (offsets +
quote, exactly what is stored today), migrated into the docx-preview DOM, and
checked against ground truth by occurrence ordinal:

| Document | Annotations | Correct | Rejected | **Wrong** |
| --- | --- | --- | --- | --- |
| `sample.docx` | 315 | 313 | 2 | **0** |
| `ambiguous.docx` | 11 | 11 | 0 | **0** |

The 2 rejections are 4-character quotes at a page boundary — too short to trust
without context. **Rejected annotations are not lost:** they remain painted in the
extracted-text pane, which stays available as a fallback view.

Even if a user attaches the wrong file, the resolver returns `not_found` for quotes
that do not exist in it — highlights appear unavailable rather than wrong.

---

## 7. Storage

### 7.1 Measured (read-only)

| Share | Quota | Used |
| --- | --- | --- |
| `rag-data` (production) | 5 GiB | **5,374,464 B (5.13 MiB, ≈0.10%)** |
| `rag-data-staging` | 5 GiB | 6,294,528 B (6.0 MiB) |

Account `ragapistorage6382`: `Standard_LRS`, SMB, `TransactionOptimized`,
HTTPS-only, public blob access disabled, share soft delete 7 days. Mounted
read-write at `/home/appuser/app/data` on `rag-api` (`AzureFile`,
`mountOptions … nobrl`), `minReplicas 0`, `maxReplicas 1`.

Vectors live in Qdrant Cloud, so the share holds only small per-document files.
About **5.36 GB** is free: ~107 originals at the 50 MB upload cap, far more at
typical sizes. **The quota is a capacity-planning item, not a blocker.** No quota
or backup setting was changed.

### 7.2 Constraints the design must respect (`DOCUMENTED`)

- **One process, one replica.** `uvicorn APP.main:app` with no `--workers`.
- **Async ingests are unbounded threads** — `asyncio.create_task(asyncio.to_thread(_run))` with no limit.
- **SQLite on SMB** uses `journal_mode=DELETE` (WAL fails on SMB). With `nobrl`, locking is local to the one client; the code itself notes this is safe only because `maxReplicas: 1`.
- **Ingest ordering:** `db.create_document` commits in its own transaction, **before** `pages.json` and indexing, with no try/finally.

### 7.3 Protocol — prototyped and tested (`storage_proto/`)

| Concern | Design |
| --- | --- |
| Atomic write | Temp file in the **same directory**, `fsync`, then `os.replace`; temp removed in `finally`. A reader sees no file or the complete file. |
| Concurrent quota | Reserve **before** writing, inside `BEGIN IMMEDIATE`, so check-then-reserve is serialised. On success, reserved bytes convert to committed in one transaction. |
| Failure cleanup | Any failure releases the reservation, removes the document directory, and marks the row `failed`. |
| Delete during ingest | Delete writes a `deleting` tombstone first; ingest re-checks status before going `ready` and aborts. |
| Serving | Only `status='ready'` rows with an owner match are served — temp files and in-flight documents are unreachable. |

Test results (`test_originals.py`, local temp directory only):

| Test | Result |
| --- | --- |
| Byte-identical round trip | pass |
| Other tenant cannot read | pass |
| 20 concurrent 1 MB uploads vs 10 MB cap → exactly 10 accepted | pass |
| Write fails mid-file → no file, no temp, no quota | pass |
| Indexing fails after write → file and quota rolled back | pass |
| Repeated failures do not leak quota (9 MB fits afterwards) | pass |
| Delete releases committed bytes | pass |
| Delete during ingest → ingest aborts, no orphan | pass |
| In-flight document never served | pass |

Every test also asserts **ledger = bytes on disk**, **no reservation at rest** and
**no temp files**. **25 consecutive runs: 225 executions, 0 failures.**

`UNVERIFIED`: that `os.replace` is atomic on the Azure Files SMB mount. This was not
tested because it requires writing to cloud storage. It must be verified against
the staging share before the storage phase ships.

---

## 8. Pre-existing issues found incidentally (not fixed here)

| Issue | Location | Effect |
| --- | --- | --- |
| Orphan document row on ingest failure | `APP/rag/service.py` (`create_document` before indexing, no try/finally) | a failed ingest leaves a row with no chunks |
| Shared debug file overwritten by every ingest | `save_chunks_jsonl(chunks, "data/chunks/chunks.jsonl")` | concurrent ingests race on one file |
| Whole upload read into memory | `payload = await file.read()` in both ingest routes | negates spool-to-disk on a small single replica |
| SQLite safe only at one replica | `APP/db.py` `_connect` | scaling out risks corruption |
| Circular import | importing `APP.parsers` before `APP.rag` | `ImportError`; works only in the app's import order |

---

## 9. Corrected work required

**Backend / ingestion**
1. Original-file storage per §7.3: `status`, `original_path`, `original_bytes`, `original_sha256` columns; ledger and reservations; atomic write; compensation; tombstone deletes.
2. `GET /documents/{id}/file` — authenticated, owner-scoped, `status='ready'` only.
3. **Native anchor pass** for XLSX (openpyxl) and PPTX (python-pptx), stored alongside Azure DI output and returned in citations. Two new MIT dependencies.
4. DOCX context anchors `{quote, before, after}` from the stored page text.
5. **Attach-original** operation for recovery: re-extract, compare fingerprints, attach to the existing `document_id`, touch nothing else.
6. Bounded ingest concurrency.

**Retrieval decision required (not a preview change):** XLSX/PPTX citations can only
target exact cells or shapes if retrieved chunks map to native units. Today's
chunks come from Azure DI text, which interleaves columns and loses dates. Either
build XLSX/PPTX chunk text from the native parse, or keep Azure DI chunks and
accept that citations resolve only to the sheet or slide. The first changes
retrieval inputs and needs its own answer-quality evaluation.

**Frontend**
7. Format-dispatching viewer, lazy-loaded per format, inside the existing vanilla-JS workspace; extracted-text pane retained as fallback.
8. XLSX: custom tabs, headers, merge handling (§2.3 fixes), sheet- and version-scoped highlighting, custom selection, formula rule (§2.4); one theming approach.
9. PPTX: structural resolver, `onRenderComplete` re-application, built-in highlight handles disposed.
10. DOCX: context resolver with ambiguity rejection.

---

## 10. Phased plan and acceptance criteria

Each phase is feature-flagged; turning a flag off returns that format to the
extracted-text pane.

### Phase 1 — Storage
- [ ] Newly ingested file is byte-identical on retrieval
- [ ] Another tenant gets 403; no unauthenticated URL exists
- [ ] N concurrent uploads never exceed the cap; ledger equals bytes on disk
- [ ] Mid-write, post-write and indexing failures leave no file, temp or reservation
- [ ] Delete during ingest leaves no orphan; in-flight documents are never served
- [ ] `os.replace` atomicity confirmed **on the staging Azure Files share**
- [ ] File survives a scale-to-zero cycle
- [ ] Ingest orphan-row issue (§8) closed by the same compensation path

**Rollback:** flag the route off; columns are additive and inert.

### Phase 2 — DOCX
- [ ] All §4 safety cases reproduce; zero wrong highlights on the §6.4 migration set
- [ ] Citation highlights only its passage; survives reload, zoom, 500 px width
- [ ] Modern-document re-upload with equal fingerprint attaches to the existing id and every existing annotation still paints in the text pane
- [ ] Legacy documents require explicit confirmation
- [ ] Both themes and mobile panes unchanged; heading semantics added

### Phase 3 — XLSX
- [ ] Native anchor pass agrees with SheetJS on 100% of units (§3.2 method)
- [ ] All 9 §3.3 citations highlight exactly one visible cell, including column 120
- [ ] All 6 merges: 1 highlighted cell and 25/25 visible-area ownership; content visible when scrolled into a tall merge
- [ ] Mouse and keyboard selection per §2.2, **with no `ag-grid-enterprise` import**
- [ ] All 10 formula cases per §2.4; genuine zero renders `0`
- [ ] Version mismatch refused; no highlight leaks across sheets
- [ ] Rendered-row count within budget on sheets with tall merges

### Phase 4 — PPTX
- [ ] Native anchor pass agrees with the renderer on 100% of units
- [ ] All 12 adversarial occurrences resolve to the correct node; stale and unknown anchors rejected
- [ ] Overlay error < 1 px after scroll, resize, zoom and slide switch, with no manual redraw
- [ ] Renderer absent from the initial bundle until a PPTX is opened

---

## 11. Open items

| Item | Status |
| --- | --- |
| `os.replace` atomicity on Azure Files SMB | `UNVERIFIED` — needs a staging write |
| Azure DI determinism across model updates | `UNVERIFIED` |
| Scroll frame rate with large `rowBuffer` | `UNVERIFIED` |
| Real-world document sizes (fixtures ≤140 KB) | `UNVERIFIED` |
| Retrieval-input decision for XLSX/PPTX (§9) | owner decision |
| Backup posture: share soft delete only, `Standard_LRS` | owner decision |

---

## 12. Reproducible commands

```bash
EVAL=<scratch>/citely-viewer-eval; cd "$EVAL"
node test-formula.mjs          # §2.4 formula matrix
node run-selection.mjs         # §2.1/2.2 custom selection + Enterprise boundary
node run-grid3.mjs             # §2.3 merge citations, scoping, scroll recycling
node merge-visual.mjs          # §2.3 merge visual ownership
node tallmerge2.mjs            # §2.3 tall merges scrolled into
node colvirt.mjs               # §2.3 column virtualization
node xlsx-join.mjs             # §3.2 openpyxl vs SheetJS identity
node run-e2e-xlsx.mjs          # §3.3 XLSX chain
node run-e2e-pptx.mjs          # §3.2/3.3 python-pptx vs renderer + chain
node run-pptx-resolve.mjs      # §3.3 12 adversarial occurrences
node isolate.mjs && node auto.mjs        # §5 geometry
node test-reject.mjs           # §4 safety suite
node test-migrate-strict.mjs   # §6.4 migration ground truth
python3 storage_proto/test_originals.py  # §7.3 storage protocol
# Azure DI, synthetic fixtures only, approved path:
REPO=<repo> EVAL="$EVAL" "$REPO/.venv/bin/python" e2e_probe.py      # §3.1
REPO=<repo> EVAL="$EVAL" "$REPO/.venv/bin/python" determinism.py    # §6.2
```

---

## 13. Answer

> **Can this stack meet Citely's requirements without paid licences or PDF
> conversion, and what must be proven before production?**

**Yes for rendering and licensing; citation precision depends on a native anchor
pass the current pipeline does not have.**

- **No PDF conversion and no paid licence** are needed, provided range selection
  is custom-built — AG Grid's own range selection is Enterprise.
- **DOCX** citations resolve against real Azure DI output with **zero wrong
  highlights**, rejecting ambiguity instead of guessing.
- **XLSX and PPTX** cannot get exact targets from today's ingestion. With a native
  Python anchor pass, identity agrees with the viewers on **23,717/23,717** cells
  and **24/24** shapes, and real citations reach exactly one cell or the exact
  characters at sub-pixel accuracy.
- **Existing documents are recoverable**, not lost: modern documents can be
  confirmed by fingerprint and attached without touching annotations, and every
  existing annotation keeps working in the extracted-text pane.

**Must be proven before production:** `os.replace` atomicity on Azure Files; the
retrieval-input decision for XLSX/PPTX; scroll performance with tall-merge
buffering; behaviour on real-world document sizes.
