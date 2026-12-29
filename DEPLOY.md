# Deploying HR Policy RAG GCP

Runbook for this project's own cloud setup. No secrets here — keys live in
`.env`, `deploy.env.yaml` and `.streamlit/secrets.toml` (all gitignored).

## Environment

| What | Value |
|---|---|
| GCP project | `YOUR_PROJECT_ID` (number `YOUR_PROJECT_NUMBER`) |
| Cloud Run service / region | `hr-rag-assistant` / `us-central1` |
| Service URL | `https://hr-rag-assistant-YOUR_PROJECT_NUMBER.us-central1.run.app` |
| Bucket | `YOUR_PROJECT_ID-policies` |
| Vector store | Qdrant Cloud, collections `hr_policies` and `hr_policies_noisy_demo` |
| LLM | `gemini-3.5-flash` on Vertex AI, **`LOCATION=global`** (it is not served from `us-central1`); Groq fallback |
| Guardrail | Model Armor template `hr-assistant-guardrail` (location `us`) |
| OAuth secret | Secret Manager `streamlit-auth`, mounted at `/app/.streamlit/secrets.toml` |

## Run locally

```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/bin/python -r requirements.txt   # plain pip fails to resolve this set
gcloud auth application-default login                          # tick every consent box
.venv/bin/python ingest.py                                     # local data/ -> GCS -> Qdrant (idempotent)
.venv/bin/streamlit run app.py                                 # http://localhost:8501
```

For the `gcloud` CLI itself (deploys, IAM, secrets) you also need a separate
`gcloud auth login` — application-default credentials do not cover it.

## Deploy / redeploy

```bash
gcloud run deploy hr-rag-assistant --source . \
  --project=YOUR_PROJECT_ID --region=us-central1 \
  --allow-unauthenticated --memory=2Gi \
  --set-secrets=/app/.streamlit/secrets.toml=streamlit-auth:latest \
  --env-vars-file=deploy.env.yaml
```

- `--memory=2Gi` is required: at 512Mi the container is OOM-killed in a loop.
- Never deploy without the `streamlit-auth` secret mounted: without it `app.py`
  starts in "open local mode" (no login) on a public URL.
- If the OAuth secret changes: `gcloud secrets versions add streamlit-auth --data-file=.streamlit/secrets.toml`, then redeploy.

## Model Armor template (one time)

`gcloud model-armor templates create` returned PERMISSION_DENIED here even for
the project owner; the REST call below worked. Enable `modelarmor.googleapis.com`
first, and grant the Cloud Run service account `roles/modelarmor.user`.

```bash
P=YOUR_PROJECT_ID; TOKEN=$(gcloud auth print-access-token)
curl -X POST -H "Authorization: Bearer $TOKEN" -H "x-goog-user-project: $P" -H "Content-Type: application/json" \
 "https://modelarmor.us.rep.googleapis.com/v1/projects/$P/locations/us/templates?templateId=hr-assistant-guardrail" \
 -d '{"filterConfig":{
   "piAndJailbreakFilterSettings":{"filterEnforcement":"ENABLED","confidenceLevel":"HIGH"},
   "maliciousUriFilterSettings":{"filterEnforcement":"ENABLED"},
   "sdpSettings":{"basicConfig":{"filterEnforcement":"ENABLED"}},
   "raiSettings":{"raiFilters":[
     {"filterType":"HATE_SPEECH","confidenceLevel":"HIGH"},
     {"filterType":"HARASSMENT","confidenceLevel":"HIGH"},
     {"filterType":"DANGEROUS","confidenceLevel":"HIGH"},
     {"filterType":"SEXUALLY_EXPLICIT","confidenceLevel":"HIGH"}]}}}'
```

## Access list

Two places must agree: the OAuth consent screen's **Test users** (Google Auth
Platform → Audience) and `ALLOWED_EMPLOYEE_EMAILS` in `deploy.env.yaml`.
Edit both, then redeploy.

## Checks

```bash
.venv/bin/python redteam_test.py         # 7 attacks, plain vs guarded -> results/
.venv/bin/python demo_reliability.py     # guardrails, scope filter, memory, cache
.venv/bin/python evaluate.py             # correctness + groundedness -> LangSmith
gcloud run services logs read hr-rag-assistant --region=us-central1 --limit=50
```

## Teardown

```bash
gcloud run services delete hr-rag-assistant --region=us-central1 --project=YOUR_PROJECT_ID
gcloud secrets delete streamlit-auth --project=YOUR_PROJECT_ID
```

Then delete the OAuth client (Console → Google Auth Platform → Clients), the
bucket, and the Qdrant cluster.

## CI

`.github/workflows/ci.yml` runs on every push and pull request: it checks that
no secret file or credential pattern is tracked (`scripts/check_no_secrets.sh`),
that every Python file compiles, runs a lint pass for real errors, and builds the
Docker image without pushing it. Deployment stays manual (the command above);
the evaluation and red-team scripts need live keys and are run by hand.
