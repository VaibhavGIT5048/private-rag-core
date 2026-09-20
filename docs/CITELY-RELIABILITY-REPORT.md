# Citely product reliability investigation — 2026-09-20

The finalized frontend remains `Citely-Modernist-Next-Final/`. Its workspace, chat, logo, layout and theme system were preserved. The changes address evidence selection and anchoring, acknowledged annotation persistence, and upload updates. Organizations/sharing, DNS, production API deployment and repository cleanup were not implemented.

## Baseline and confirmed causes

The isolated fix branch starts at `origin/develop c9c4147`, whose tree matched `origin/main 01072e4`. The original checkout initially had 117 deleted export files and untracked `.next/trace` on local `develop 5ef1909`; these were preserved throughout the investigation. Before the fix push, develop independently advanced to `df21a28`, accepting those deletions and tracking the trace. The original checkout became clean at that commit. The fix branch incorporated this concurrent update with a normal merge. See the [complete cleanup inventory](CITELY-CLEANUP-AUDIT.md).

Before editing, the live `/dev` studio JS hash matched the finalized source. Pages run `35468523164` had succeeded. The staging API ran image `85a2497863b3f1919bae2828957b55774d1cc994`, Azure revision `rag-api-staging--0000028`; its APP tree matched develop. The dev bundle targeted the staging API. CORS preflight from `https://citelyapp.tech` succeeded. No service worker was found; JS used a 600-second cache lifetime. Routing, the custom domain, CORS and stale frontend assets were not demonstrated causes. No domain configuration was changed.

| Symptom | Demonstrated defect | Change and evidence |
| --- | --- | --- |
| Too many similar citations | The backend returned all context chunks as citations, regardless of which passages the answer used. Filename/page markers could not distinguish several passages on one page. | Model-selected passage IDs and verbatim quotes now drive sources. Stable identities deduplicate exact evidence, without a two-citation cap. Explicit provider citations remain usable if inline markers are omitted. Two separate quotes from one chunk remain separate evidence. Old histories are labeled as retrieved sources because actual usage was not recorded. |
| Broad or incorrect highlights | Overlap merging widened ranges without reliably matching the quote; Python offsets counted code points while JavaScript slices count UTF-16 units. Small sections could also merge across pages. | Preserve actual quote ranges, validate against canonical text/version, convert API offsets explicitly to UTF-16, and prevent cross-page chunk merges. Missing/stale/ambiguous anchors stay unhighlighted and show the unavailable-location message. |
| Unreliable manual highlighting | Clicking Highlighter could destroy an existing selection; legacy previews had no stable extraction identity; the server did not check a quote against its page and extraction version. | Capture selection before focus loss, preserve text nodes exactly, validate UTF-16 range/quote/version server-side, surface errors, and show Saved only after acknowledgment. Versioned legacy previews support new annotations independently of old citations. Actual API/browser save → reload → delete → reload passed. |
| Evidence lost before generation | Reranker membership was retained but its order was discarded. Neighbors could take priority over direct hits under the token budget. Missing quality metadata was treated as failed. | Preserve reranker order, put direct hits before neighbors, keep unknown quality neutral and explicit failed quality penalized, and bound context strictly. Self-contained questions bypass history rewriting. Regressions cover late evidence and heading/page boundaries. These are proven defects, not proof of the original live denial's cause. |
| Unsupported answer | In an approved real Azure call, an unrelated budget question received a cited answer about the document's token budget: shared vocabulary was mistaken for answering the requested subject. | The generation instruction now requires matching the requested subject/relationship. Final Azure comparisons returned a limited-context response with zero sources for the unsupported question under both weighting settings. A generic absence guard prevents retrieved top-k passages from supporting a document-wide denial; safety validation remains enabled. |
| Upload appears to refresh page | A browser probe of the deployed code counted **0 navigations, 3 root replacements**, with a different workspace node after upload. Status callbacks called the full `render()`. | Patch only the affected file row. Concurrent jobs use serial, bounded, abortable polling and backoff; workspace switch/sign-out stops obsolete work. The real integration test preserved the same workspace/search nodes, selection and unfinished modal while two uploads completed through a transient 503. |

The artifact cache now includes index/page file modification identity; invalidation clears versioned entries for the same owner/document. There is no separate retrieval-result or generated-answer cache in this path. No owner boundary was relaxed. Annotation writes reject wrong owners, stale versions (409), invalid Unicode boundaries and mismatched quotes (422).

## Did the quality gate cause the denial?

**Not demonstrated. Do not disable it.** The actual synopsis was available locally and was traced through extraction, page text, chunks, indexing, dense/BM25 retrieval, quality weighting, reranking, expansion and context selection. With both the baseline and fixed local retrieval implementations, its supporting section reached context for the direct question and both paraphrases, under normal and neutral chunk-quality weighting. The relevant chunk scored 7/7 and passed. No stage dropped the section in this reproduction.

There are distinct controls: parser/extraction quality and fallback, chunk quality scoring, the 0.7 retrieval penalty for failed chunks, and answer/security validation. The scoring/penalty remains active; neutral weighting exists only in the diagnostic comparison. Section adjacency now requires a real matching section rather than two missing section values. Unicode lexical tokens are retained. No question-specific answer or bypass was added.

After explicit user approval, the same synopsis passages were sent to the configured Azure OpenAI endpoint. Final generation used the actual `RAGService.answer` path, including output validation, citation mapping and disposable SQLite history persistence:

| Question | Normal weighting | Neutral weighting |
| --- | --- | --- |
| Explain the quality gate. | Supporting section in context; correct explanation; 2 located citations | Supporting section in context; correct explanation; 2 located citations |
| How are weak chunks scored and handled? | Correct scoring/penalty explanation; 2 located citations | Correct explanation; 1 located citation |
| What checks assess chunk quality? | Correct four factors; 1 located citation | Correct four factors; 1 located citation |
| What is the lunar cheese budget? | Limited-context response; 0 citations | Limited-context response; 0 citations |

The first approved generation run exposed the unrelated-topic substitution above; a subsequent run exposed providers omitting inline markers despite returning explicit quotes. Both were repaired and the final comparison verified the resulting behavior. Source count varies with selected evidence; no fixed count is imposed. Azure's existing unsupported-parameter retry handled initial 400 responses; final generation calls succeeded.

The [sanitized diagnostic evidence](CITELY-RELIABILITY-EVIDENCE.json) records the source-file hash, disposable document/conversation IDs, extraction version, context hashes, retrieval presence flags, correlation IDs and returned ranges. It excludes private source passages, prompts, generated synopsis answers, credentials and tokens.

**Limits:** DOCX extraction for this diagnostic used local XML, explicitly not Azure Document Intelligence pagination. It used real local BGE embeddings/FlashRank plus the configured real Azure chat provider and disposable Qdrant/SQLite. The exact live account's original extracted pages, index, history and failing request were not available. Therefore the first failing stage of that historical denial remains unproven; the controlled diagnostic cannot establish it. The fixes improve demonstrated failure modes without claiming that the original live request was reproduced. LLM grounding remains probabilistic; the comparisons are observed results, not a guarantee for every question.

## Integrated acceptance evidence

The disposable integration API uses the real auth routes with a disposable password account, parser, embeddings, vector retrieval, page storage, annotations, notes, jobs and SQLite. Only its chat provider is deterministic so browser assertions remain repeatable; this fixture does not substitute for the separate real Azure checks. It never loads the project's `.env`, mutates live accounts, sends email or accesses production stores.

| Scenario | Document / conversation | Extraction and request evidence |
| --- | --- | --- |
| Existing history with missing offsets | `1514e10f-0de2-4d57-9b1c-19426eafdf6c` / `org:1514e10f-0de2-4d57-9b1c-19426eafdf6c` | Old answer remained unchanged and unhighlighted. Independent backward selection across spans saved against `legacy-preview-d46f6c60c425f248193b`, survived reload and remained deleted after another reload. |
| Same legacy document, new question | Same IDs | Request `e76f5d41-e3d9-4aae-9dbc-c99f21fb8b24`; ranges 39–142 and 1556–1623 in the versioned preview. Each click selected its exact quote. |
| Fresh ingestion, new conversation | `b7511b07-0212-4cef-a540-a2ba26e1cf90` / `org:b7511b07-0212-4cef-a540-a2ba26e1cf90` | Request `d45d81c2-a196-4d38-949d-dd001a50da47`; version `1:e56f6f8aa365672d59bf`; UTF-16 ranges 39–142 and 1421–1488. Kept citations survived reload. |

Screenshots: [two exact citations](citely-reliability-screenshots/real-api-citations-Disposable-synopsis.txt.png), [manual highlight after reload](citely-reliability-screenshots/real-api-legacy-highlight.png), [unfinished modal preserved through uploads](citely-reliability-screenshots/real-api-upload-no-refresh.png), [dark mode](citely-reliability-screenshots/precise-dark.png). These contain only disposable fixture data. Upload runtime assertions, rather than the screenshot alone, establish zero navigation and preserved DOM identity.

Current test output:

```text
python -m unittest discover -s tests -v
Ran 158 tests in 6.102s
OK

npm test
tests 24 / pass 24 / fail 0

CITELY_INTEGRATED=1 npm run test:browser
26 passed (25.5s)

npm run typecheck: exit 0
BASE_PATH=/dev NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 npm run build: exit 0

verify_persistence.py:
PASS: real API annotation create/reload/delete, note save/reload, stale 409,
restore appended revision 3.
```

The actual starting backend suite contained 139 tests, not the historical 125. All current tests pass. Frontend checks include invalid/missing ranges, offset zero, Unicode/codepoint compatibility, exact whitespace/CRLF, independent ranges, citation activation/load races, cross-inline and backward selection, cross-page rejection, save failures, persistent deletion, notes reload, visible 409 handling and revision restore. Polling tests cover terminal states, retries, non-overlap, cancellation and deadlines. The five actual API browser cases are opt-in; ordinary CI runs the other 21 browser cases and reports the five integrated cases skipped.

Reproduce integration locally with dependencies/models already installed:

```sh
# Terminal 1, repository root. Uses temporary state and loopback port 8000.
FLASHRANK_CACHE_DIR=/path/to/existing/flashrank_cache .venv/bin/python scripts/citely_test_server.py
# Terminal 2. Restart the disposable API before repeating the full suite.
BASE_PATH=/dev NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 npm --prefix Citely-Modernist-Next-Final run build
CITELY_INTEGRATED=1 npm --prefix Citely-Modernist-Next-Final run test:browser
```

`scripts/diagnose_citely.py DOCX --offline --output /tmp/diagnostic.json` runs local extraction/retrieval only. Add `--local-extraction --env /path/to/.env` without `--offline` only when authorized to send source passages to that configured chat provider. Raw diagnostic output files may contain private answers; do not commit them. `scripts/probe_deployed_upload.cjs` runs the public deployed UI with every API call intercepted, so it does not mutate live data.

## Legacy handling and remaining limits

No history deletion or bulk migration is required. Existing histories retain their old source metadata; the UI labels these as retrieved sources, preserves navigation and does not automatically paint them as proven used evidence. Valid old codepoint ranges are converted at the boundary. Missing ranges are never expanded to a paragraph/page. For new questions, safe backfill requires a unique quote in the correct version. Ambiguous/stale anchors remain unavailable.

Documents missing original canonical pages expose an explicitly hashed `legacy-preview-*` index reconstruction for new manual selections. This is not claimed to reproduce the original document pagination. Re-ingestion can provide canonical pages if desired, but old history is preserved and old highlights are not silently moved to a new extraction. No database schema migration is required.

Upload jobs use the existing backend's in-memory job store. Browser polling can resume a known job, but a backend restart can lose that job; the inline error permits retry. A lost upload-acceptance response before the browser receives a job ID cannot guarantee job resumption. No new persistent job infrastructure was added. Production-account mutation tests were not performed.

## Commits and deployment

- `e4cbf86` — evidence selection, retrieval ordering, Unicode/version validation and backend regressions.
- `9014e88` — citation renderer, legacy evidence distinction and acknowledged manual-highlight persistence.
- `91dd7ea` — incremental upload updates, cancellable concurrent polling and disposable integration tests.
- This report and the cleanup proposal are a separate documentation commit; `git log` records its hash.

Deployment verification is recorded in the follow-up status section after the authorized develop push. No original-worktree cleanup changes are included in these commits.

## Deployment verification

The authorized push succeeded at `16e4e1c` after incorporating concurrent cleanup `df21a28` with merge `671e581`. [Pages run 35472938914](https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/35472938914) succeeded. The live preview is [citelyapp.tech/dev](https://citelyapp.tech/dev/).

The deployed `/dev/citely.js` SHA-256 exactly matches committed source: `ab94cb604054dad889dbaa51a4dae50c5c6a2b247c7f86c787ff7233a0c3b228`. All **21 citation/notes browser checks passed against the live frontend (12.5s)**, with disposable intercepted API responses. The live upload probe returned `browserNavigations: 0`, `rootReplacements: 0`, `sameWorkspaceNode: true`, compared with 0 / 3 / false before the fix. These read-only live UI checks do not claim real-account backend mutations.

[Full CI run 35472938910](https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/35472938910) succeeded: 158 backend tests (10.807s), 24 frontend unit tests, 21 browser tests (13.0s), five explicitly skipped opt-in integrated cases, typecheck, static export and Docker build. The five integrated cases passed locally as part of the 26-test real API/browser run documented above.

[Azure staging run 35472938913](https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/35472938913) succeeded. The deployed image is `ghcr.io/vaibhavgit5048/private-rag-core-api:16e4e1c860a4c56d85a450574a8d4f1370e59b1b`. Revision `rag-api-staging--0000029` was independently verified **Healthy**, and public OpenAPI now exposes `SourceChunk.offset_unit` (`codepoint`, `utf16`) and `evidence_role` (`cited`, `legacy-context`). Verification waited for the actual new revision: the workflow initially reported success while the previous revision still answered health checks. No production API deployment was triggered.

The final follow-up changes only this report and the todo status; it does not change the verified runtime code. The original local develop checkout is fast-forwarded only after confirming it is clean. No remaining uncommitted product fixes or cleanup operations are left by this investigation.
