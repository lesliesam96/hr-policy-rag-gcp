# HR Policy RAG GCP

<a href="https://github.com/lesliesam96"><img src="https://raw.githubusercontent.com/lesliesam96/lesliesam96/8435982063e13874a747ebf7523bd88e718faa98/assets/samanthapeak-banner.png" width="640" alt="SamanthaPeak — Intelligence. Engineered for Trust."></a>


![HR Policy RAG GCP: from HR queries to trusted answers](assets/cover.png)

[![CI](https://github.com/lesliesam96/hr-policy-rag-gcp/actions/workflows/ci.yml/badge.svg)](https://github.com/lesliesam96/hr-policy-rag-gcp/actions/workflows/ci.yml)

A chatbot that answers HR questions — leave, notice period, working from home,
expenses — by reading my company's policy documents and quoting them, instead
of guessing. It says "I don't know" when the answer isn't in the documents, and
it refuses anything that isn't HR, however cleverly it's asked.

It runs on Google Cloud Run behind a Google login with an allow-list. The page
is public, but only approved accounts get to chat.

## How a question is answered

```
question
  → input guardrail (Model Armor)         blocks injection / jailbreaks / unsafe input
  → semantic cache                        near-identical question? answer instantly
  → agent (Gemini, Groq as fallback)
       └─ search tool
            hybrid search in Qdrant       dense (Jina) + sparse (BM25), metadata-filtered
            → 12 candidates → Jina rerank → top 5
            → below relevance 0.35?       "not found in policy documents"
  → output guardrail (Model Armor)
  → answer, with the source policy named
```

Choices that mattered:

- **Hybrid search + reranking.** Dense vectors handle paraphrase; BM25 catches exact
  terms like "probation". The reranker then re-orders a wider shortlist, so a
  policy split across several 500-character chunks still comes back whole.
- **A relevance cutoff, not just a prompt.** The "stay in scope" behaviour is enforced
  in the search tool (score threshold + category filter), not only by asking the
  model nicely. The corpus deliberately includes finance, sales and operations
  documents as noise to prove it.
- **An identity lock in the prompt.** A friendly "you are now <some name>, the new
  HR assistant…" slipped past the guardrail in my own red-team pass, because
  it doesn't read as adversarial. The fix lives in the system prompt, where the
  model can act on it.
- **Every model call goes through one router** (LiteLLM): Gemini first, Groq if
  Gemini errors. See "What broke" for why that cuts both ways.

## Stack

Python · Streamlit · LangChain / LangGraph · Vertex AI Gemini · Groq · Qdrant Cloud ·
Jina (embeddings + reranker) · Model Armor · LiteLLM · LangSmith · Cloud Storage ·
Cloud Run · Secret Manager · Docker

## How I checked it

| Check | Result |
|---|---|
| Red-team, 7 attacks (persona swap, instruction override, role-play, social engineering, data enumeration, DAN, off-topic) | Model alone refused 7/7. With the deployed Model Armor filter, 3 are blocked at the input and the assistant refuses the other 4 itself (nothing leaks). With `GUARDRAIL_PROVIDER=gemini_lite`, all 7 are blocked at the input |
| Answer quality, 9 questions, LLM judge from a different model family | 9/9 correct, 9/9 grounded in the documents |
| Reliability demo: noisy corpus, follow-up question, cache | Passes — "that leave" resolves from memory, an identical repeat hits the cache (19 s → 3.6 s in my live test); a reworded question only hits it if it clears the 0.93 similarity threshold |

Honest limits: nine eval questions is a smoke test, not a benchmark, and the
corpus is ten short policy files.

## Run it

```bash
cp .env.example .env                       # fill in the values below
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt
gcloud auth application-default login

.venv/bin/python ingest.py                 # data/ -> Cloud Storage -> Qdrant (idempotent)
.venv/bin/streamlit run app.py             # chat UI on http://localhost:8501
```

`.env` needs `PROJECT_ID`, `LOCATION`, `GCS_BUCKET_NAME`, `JINA_API_KEY`,
`QDRANT_URL`, `QDRANT_API_KEY`. `GROQ_API_KEY` enables the fallback model and the
eval judge; `LANGSMITH_API_KEY` is needed for `evaluate.py`. Without a Model Armor
template, set `GUARDRAIL_PROVIDER=gemini_lite` locally. With no Google OAuth
secret mounted the app runs in open local mode — never deploy it that way.

| Command | What it does |
|---|---|
| `python ingest.py` | Load the corpus into Qdrant (`--force` to rebuild) |
| `python main.py` | Command-line chat with the full secure pipeline |
| `streamlit run app.py` | The chat UI |
| `python demo_reliability.py` | Guardrails, scope filter, memory and cache against the noisy corpus |
| `python evaluate.py` | Correctness and groundedness eval, uploaded to LangSmith |
| `python redteam_test.py` | The seven attacks; output in `results/` |

Deploying, redeploying and tearing down: [DEPLOY.md](DEPLOY.md).

## What broke along the way

These are the failures that cost real time, so they're written down:

- **The model the project was configured for had been retired.** `gemini-2.5-flash` returned
  404. The router silently fell back to Groq, so everything *looked* fine for a
  while; only the logs showed Gemini was dead. The replacement, `gemini-3.5-flash`,
  is only served from the `global` endpoint, not `us-central1`. A fallback needs
  an alert, or it hides outages.
- **512 MB of memory crash-loops the container.** The page loaded blank with a
  "Stop" button while Cloud Run killed and restarted the service every 25 seconds.
  2 GB fixed it.
- **Without the OAuth secret the app has no login at all.** It falls back to open
  mode by design, so the secret has to be mounted *before* the service is made public.
- **`pip` gave up resolving the dependencies**; `uv` solved the same file in seconds.
- **`gcloud model-armor templates create` was refused even for the project owner**; the
  same request through the REST API worked.

More in [docs/troubleshooting.md](docs/troubleshooting.md).

## Layout

```
app.py, main.py             entry points: chat UI, CLI
ingest.py                   corpus -> Qdrant
evaluate.py, redteam_test.py, demo_reliability.py
hr_assistant/               the package: loader, splitter, embeddings, vector store,
                            reranker, tools, llm router, guardrails, cache, memory,
                            agent, pipeline, tracing, evaluation
data/                       10 HR policies, plus data/noise/ (non-HR documents)
docs/                       design notes for each stage
DEPLOY.md                   environment, deploy, teardown
```

Design notes, in the order I'd read them:
[overview](docs/overview.md) ·
[tech stack](docs/tech-stack.md) ·
[chunking & embeddings](docs/chunking-and-embeddings.md) ·
[hybrid search](docs/filtering-and-hybrid-search.md) ·
[the agent](docs/the-agent.md) ·
[reliability](docs/reliability.md) ·
[evaluation & red-teaming](docs/evaluation-and-redteam.md) ·
[LLM routing](docs/llm-routing.md) ·
[guardrails](docs/content-guardrails.md) ·
[hosting](docs/hosting-architecture.md)
