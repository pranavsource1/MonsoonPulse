# Retrieved guidance and advisory safeguards

Run the preview from the repository root using the project environment:

```powershell
.\.venv\Scripts\python.exe -m monsoon kb build
.\.venv\Scripts\python.exe -m monsoon advisory --persona farmer --region kerala/wayanad
```

The registered collection covers agrometeorology, crop practices, flood preparedness and reservoir operations. Retrieval uses MiniLM and FAISS when the local embedding model and current index are available. A missing model or index switches retrieval to local keyword search over the same registered passages. Both paths apply region, persona, relevance, number and citation checks. A request with no eligible passage returns **Insufficient grounded guidance**. [Registering sources](../knowledge_base/README.md)

The advisory command accepts `--query` for local retrieval and `--evidence` pointing to a JSON file or `-` for standard input. Evidence is the trusted boundary for tool calls. It contains optional `forecast`, `phase`, and `data_freshness` objects:

- `forecast` has a `tool_call_id` and a `values` array. The array uses the records emitted by `python -m monsoon forecast`. For officer rankings, supply the districts for a single common issue date.
- `phase` has its own `tool_call_id` and a `value` containing a Phase 2 result.
- `data_freshness` carries the tool's `status` and optional `observed_at` timestamp. The local preview does not infer live freshness from historical files.

Farmer previews include district rainfall facts in millimetres. Municipal officer previews rank districts by their highest heavy-rain probability over the first three forecast leads. Reservoir operator previews include rainfall ranges and monsoon phase where supplied. They represent rainfall evidence, without a discharge or inflow estimate. Researcher previews include the structured tool records for the requested region. Confidence remains unset until the later Verifier can account for forecast skill and the evidence.

## Retrieval and draft checks

The model encodes registered excerpts and queries locally with the pinned MiniLM revision. FAISS ranks unit-normalized vectors by cosine similarity. Region, persona, and a configurable similarity cutoff constrain candidates. The persisted index is bound to the corpus and embedding revision. Files with changed text or registration require a rebuild. Chunk IDs are derived from the document ID, section, page, and exact normalized text. [MiniLM model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)

Recommendations quote intact, eligible excerpts and list the retrieved chunk IDs. The advisory also returns each used source's publisher, document ID, title, link, section and available page. The number guard checks dates and unit-bearing quantities against the matching tool records. It recognizes ISO and English calendar dates, rainfall unit conversions, percentages, numerical ranges, and duration conversions. Exact wording rules also block unsupported text, including disguised numerical claims. An excerpt with an unsupported numeric claim stays out of the recommendations.

The optional model can pick among checked excerpts, headline options and tool-derived rationales. Its draft cannot modify facts, confidence, source metadata, or the region. Any invented quantity, citation, altered excerpt, or unsupported phrasing is rejected. An invalid draft gets one regeneration attempt. Unavailable providers or repeated rejections use the deterministic template. The final result exposes attempt codes for Phase 5 logging.

## Optional provider configuration

Default execution uses the deterministic template. Set variables in your shell to select an optional provider:

| Provider | Variables |
| --- | --- |
| Ollama | `MONSOON_LLM_PROVIDER=ollama` and `MONSOON_LLM_MODEL`. The default URL is `http://127.0.0.1:11434`. |
| OpenAI-compatible endpoint | `MONSOON_LLM_PROVIDER=api`, `MONSOON_LLM_MODEL`, service base `MONSOON_LLM_URL` including its version prefix, and `MONSOON_LLM_API_KEY`. The endpoint needs JSON response support. |

Set `MONSOON_LLM_URL` to override the Ollama base address. The API integration sends only checked excerpt and wording options. Keep API keys in environment variables. Full forecast consistency checks, confidence composition, and audit persistence belong to Phase 5.
