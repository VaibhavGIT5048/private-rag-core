# Citely local handoff — 12 October 2026

Continue on fix/current-answer-polish, based on origin/main 53f673b (latest fetched during this session). Changes are local only; nothing was pushed or deployed. The new OCR pipeline below is proposed, not implemented.

## Saved implementation

Preserves the newer workspace, original-file viewer and streaming. Adds quote-specific E citation IDs, compact numbered citations with accessible evidence previews, adjacent duplicate suppression, safe legacy table line breaks, and clearer answer-generation instructions. Summary handling remains intact. Evidence checks verify quote provenance; they are not a full semantic entailment verifier.

Changed code: APP/rag/{service,evidence,streaming}.py; public/citely.{js,css}; corresponding Python and browser tests.

Earlier validation: backend validation/style/format/streaming/citation/guardrail tests passed; frontend unit tests 84 passed; selected Playwright suites 33 passed; frontend production build passed. Added E-ID tests also passed. No successful live model quality evaluation was completed. Automatic approval review blocked a tool-driven live request containing uploaded slide text to the external model provider; obtain explicit authorization for that particular live test before retrying. Do not claim model quality has been demonstrated by mocked tests.

## Local testing tomorrow

Working folder: original repository under Documents. Branch: fix/current-answer-polish.

Direct workspace: http://127.0.0.1:3000/studio.html?desk=076657ae-c090-49ad-a421-c1108c800df2&space=org

Existing local test account: local-chat-test@example.invalid. Do not put authentication tokens or API keys in this file. Existing browser profile may retain its login. Local data lives outside the checkout under ~/.rag-data/private-rag-core. Preserve .env, .venv and node_modules. Do not overwrite local database or uploads.

Backend from repository root:

```sh
ORIGINALS_ENABLED=true NATIVE_CHUNKS_PPTX=true NATIVE_CHUNKS_XLSX=true CORS_ALLOWED_ORIGINS=http://127.0.0.1:3000,http://localhost:3000 .venv/bin/python -m uvicorn APP.main:app --host 127.0.0.1 --port 8000
```

Frontend from Citely-Modernist-Next-Final:

```sh
BASE_PATH='' NEXT_PUBLIC_BASE_PATH='' SITE_URL=http://127.0.0.1:3000 NEXT_PUBLIC_SITE_URL=http://127.0.0.1:3000 NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000 NEXT_PUBLIC_VIEWER_DOCX=true NEXT_PUBLIC_VIEWER_XLSX=true NEXT_PUBLIC_VIEWER_PPTX=true npm run dev -- --hostname 127.0.0.1
```

Check existing listeners before starting duplicate servers. Existing sessions may still serve /private/tmp/citely-current-answer-polish. Restart from Documents when needed. Missing composer in the last screenshot was reproduced with an oversized automated browser viewport; using viewport:null matched the actual window and restored visibility. Recheck at normal laptop viewport before changing layout.

## Proposed affordable Azure image/formula ingestion

Current code has a Mistral OCR adapter, but the PPTX route uses local_pptx then azure_di. Native PPTX extraction skips pictures, charts and SmartArt, and nonempty structured output stops fallback. Therefore having Mistral configured does not mean embedded slide images are indexed.

1. Keep native text/tables and original slide numbering. Inventory all slide pictures, charts and other visual regions even when native extraction succeeds.
2. Render slides locally to PDF/PNG, preserving original display and citation coordinates. OCR unresolved visual regions or selected rendered slides. Avoid one paid OCR request per tiny image; batch by slide where sensible. Deduplicate repeated assets by content hash and classify decorative logos conservatively, not solely by image size.
3. Start with Azure Document Intelligence Read for ordinary image text. Route mathematical/dense/table slides to Layout with the formulas add-on. Direct Office extraction does not process embedded images, so submit rendered images/PDF instead. [Microsoft layout documentation](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/prebuilt/layout?view=doc-intel-4.0.0).
4. Preserve formulas as LaTeX and bounding polygons plus the source crop. Azure's formula confidence is documented as hard-coded: do not treat it as an accuracy score. Flag ambiguous symbols; test recurrence relations, subscripts, fractions, superscripts and matrices. [Formula extraction](https://learn.microsoft.com/en-us/azure/ai-services/document-intelligence/concept/add-on-capabilities?view=doc-intel-4.0.0).
5. Optional small vision deployment only for meaningful diagrams/chart relationships not recoverable by OCR. Evaluate available Azure deployments and offer eligibility before choosing one. Store generated descriptions separately from literal OCR; never label a generated caption as an exact source quotation.
6. Merge native and OCR content by slide and region, remove duplicate text, then chunk/embed through existing RAG. Store document ID, original slide, shape/region, extraction method/version and source crop. Citations to image evidence must open/highlight that region, not fabricate native character offsets.
7. Cache by document/image hash and extractor version. Apply per-upload page limits, retry limits and a hard application spending cap. Azure budget alerts alone are not a hard spending stop. Reindex existing originals after validation; show partial extraction failures rather than silently marking everything complete.

Use pay-as-you-go OCR rather than a dedicated model endpoint for every slide. Price depends on region, offer and add-ons; confirm Azure credit eligibility and actual rates in your subscription before enabling paid processing. [Azure pricing](https://azure.microsoft.com/en-us/pricing/details/document-intelligence/). No paid OCR calls or cloud resources were created for this plan.

Acceptance cases: image-only slide; mixed native text plus screenshot; formula recurrence; diagram; repeated logo; failed OCR; true slide counts; original preview/thumbnail preservation; citation opens exact evidence. Evaluate extraction accuracy, answer coverage and cost on a small representative batch first.

## Local branch preservation

Cleanup retains main and fix/current-answer-polish. Other local branch tips and worktree changes are backed up in the repository's .git/local-backups directory with a manifest, Git bundle, patches and untracked-file archives. Original checkout's unfinished work is stashed before switching to the current branch. Other worktree directories are preserved; their branch names can be removed after detaching at the same commit. Remote branches are not deleted or pushed.

To inspect saved work use git stash list and inspect the backup manifest. Recover a deleted branch from the bundle with git fetch /absolute/path/repository.bundle refs/heads/NAME:refs/heads/NAME. Apply old stashed work only in a separate checkout of its original commit; do not blindly apply the obsolete workspace changes to this new branch.
