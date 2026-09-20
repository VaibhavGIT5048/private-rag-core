# Supported-answer validation — 2026-09-20

## Problem and correction

The synopsis's embedding, hybrid retrieval and generation-model questions produced correct Azure answers, but the old output validator replaced them because it classified `bge-m3`, `Qdrant` and `gpt-5-mini` as infrastructure leaks. The newly added absence check also replaced a correct PII answer because it matched the ordinary phrase “do not include.” Final responses therefore lost their answers and citation markers; the service correctly removed sources after replacement, making the false refusals particularly confusing.

Public technology names are now ordinary document facts. Actual operational identifiers require attribution to checked source quotations. Hidden-instruction markers, internal boundary markers and recognizable credentials/private keys remain blocked even if quoted from a source. This is a targeted output safeguard, not comprehensive secret detection or PII redaction.

Generation distinguishes `supported` from `insufficient_evidence` internally. The absence check is scoped to explicit claims about a document's coverage; negative facts about products, contracts or implementation status are preserved. A direct source statement about its own coverage can be quoted. The source remains untrusted data throughout generation and retry.

Selected quotes are checked against the supplied passages. Missing/invented quotations or unsupported document-wide denials get one bounded regeneration using the original question and passages. Rejected answer text is never inserted into the trusted instruction. If repair still fails but valid selected quotations remain, the service returns only those verified excerpts with citations, discarding the unverified generated prose. If no verified evidence remains, it reports a verification failure rather than pretending the document lacks information. Genuine insufficient-evidence responses retain a separate message and no citations.

Canonical page/version/UTF-16 validation remains in `source_for`. Quote provenance does not prove that every generated claim logically follows from the quote; this change is not a complete semantic verifier. Model interpretation can still fail. The regression suite prevents the demonstrated technical-name and negative-statement failures from silently returning.

## Regression coverage

`tests/test_answer_validation.py` runs real `/query` and history routes with disposable SQLite, the real service/validator/citation mapper, and fixture retrieval/provider transport. It verifies final JSON and saved history, not only raw model output. Cases cover:

- Technical names, dimensions, model architecture and attributed operational identifiers.
- Supported negatives for PII, contract renewal, tracking software, contamination and report coverage.
- Unsupported questions with no citations, regardless of provider-supplied citations.
- Unsupported document-wide denials, missing evidence and invented quotes.
- A successful single repair, exhausted repairs, provider failure and verified partial-evidence fallback.
- Protected instructions/credentials in both answer text and citations; source text cannot exempt these checks.
- Document instructions remain in the untrusted user payload during initial generation and repair.
- Exact UTF-16 quotes after API serialization and history reload.

The existing CI unittest discovery automatically runs these cases. `test_guardrails.py` also verifies legitimate technical names and protected material explicitly; its old weak assertion was replaced with a direct assertion that protected responses actually change.

Local result: **175 backend tests passed in 5.776 seconds**, including the existing owner isolation, injection, annotations and notes tests. No frontend product code, schema migration, authentication or owner filtering changed.

## Real Azure and browser results

The user-authorized test used the actual synopsis, real local BGE/FlashRank retrieval, a disposable Qdrant/SQLite index, and the configured Azure chat endpoint. DOCX text was extracted locally via XML, not through Azure Document Intelligence; this is not a replay of a live account's original ingestion or stored history.

| Question group | Final result |
| --- | --- |
| Quality gate and two paraphrases | Three supported generated answers |
| Embedding model/dimensions | Supported answer with three exact citations |
| Hybrid retrieval | Supported answer with four exact citations |
| Chunking comparison | Correct times, counts and pass rates |
| Horizontal scaling | Correct SQLite/SMB limitation and migration plan |
| RAGAS metrics | Correct four metrics |
| PII status | Verified source excerpt stating planned, not implemented; one exact citation |
| Generation model | Correct Azure GPT-5-mini answer and two citations |
| Lunar budget and enterprise subscription price | Two correct insufficient-evidence responses, zero citations |

The model inserted ellipses into PII quotations in both attempts. Instead of inventing offsets or suppressing the real source answer, the bounded fallback retained the verified “No PII detection yet” passage. Thus the 12 cases comprise nine generated answers, one verified-excerpt answer and two limitations, not twelve successful free-form generations.

All 12 actual diagnostic responses were replayed into the deployed frontend with every API request intercepted. **All 19 citation clicks passed**: exact text, matching extraction version, explicit UTF-16 units, one active citation, and no full-page fallback. This tests the real frontend with actual model output while avoiding live-account mutations. Screenshots and raw diagnostic answers remain in temporary local artifacts because they contain the supplied document's text.

Reproduce the approved diagnostic:

```sh
FLASHRANK_CACHE_DIR=/path/to/cache HF_HUB_OFFLINE=1 .venv/bin/python scripts/diagnose_citely.py /path/to/synopsis.docx --local-extraction --env /path/to/.env --regression --normal-quality-only --output /tmp/validation.json
node scripts/verify_citely_answers.cjs /tmp/validation.json /path/to/synopsis.docx /tmp/validation-browser
```

The first command sends retrieved text to the configured provider; run it only with authorization for that document/endpoint. Neither command modifies real user documents or conversations. Diagnostic output may contain private source quotations; do not commit it automatically.

## Operations

Query timing logs include `validation_reason`. Repair attempts log the reason and attempt number; provider failures log only the exception type. Source passages, rejected generated text, credentials and full prompts are not added to these logs. A repair adds at most one provider request; no unbounded retry loop was added.

## Verified dev deployment

- Backend implementation: `81fbd5b4f13fd89d17ff81cf4adbd85411fc5ca1`.
- Browser-test timing fix: `9674cbb07cc08798025761e0eff02a19b134bf98`. The test now waits for the actual page-request failure before making its fixture healthy; 20 consecutive local runs passed. No product styling or behavior changed.
- [CI at 9674cbb](https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/35475163793) passed: 175 backend tests, 24 frontend unit tests, 21 browser tests, typecheck, production build and Docker builds. Five browser tests requiring a separate real API fixture were skipped in CI.
- [Azure deployment](https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/35474914506) succeeded. Azure reports `rag-api-staging--0000030` as both latest and latest-ready, with health `Healthy`, serving the immutable image tagged with the full backend implementation SHA above. The public health endpoint returned API OK, Qdrant up and OpenAI up.
- [Pages deployment](https://github.com/VaibhavGIT5048/private-rag-core/actions/runs/35475163791) succeeded. Preview: https://citelyapp.tech/dev/.

Ask the question again to exercise the corrected generation path; existing saved replies retain their original text. The real-provider synopsis checks described above used the implementation locally, while the deployed revision was verified through Azure image/readiness and public health checks; no authenticated live-account query was fabricated.
