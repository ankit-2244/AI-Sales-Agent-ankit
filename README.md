# Entermind Sales Agent RAG

Grounded sales answers from a company website. Built from the two one-pagers in `docs/`:

- `Guidelines.pdf` — shared platform spec (aliases, harness loop, guardrails)
- `Sales-Agent.pdf` — ingest → sourced profile → hybrid retrieval → admin publish → grounded reply

The live video call, avatar, TTS, and CRM sync from the PRD are out of this folder. This is the RAG system those later pieces would call.

## What you get

1. Crawl a site (or load the built-in Northline Climate demo)
2. Split pages into chunks and keep **only sourced facts** (every fact has a URL)
3. Hybrid retrieval: **BM25 + hashed vectors + Reciprocal Rank Fusion**
4. Admin review, reject, pin answers, then publish
5. Chat that refuses invented prices, discounts, delivery dates, and compliance claims
6. Traces and a local lead capture form

It runs fully offline for ingest + retrieval + extractive answers. Add `XAI_API_KEY` if you want conversational Grok replies through the model gateway.

## Run it (3 steps)

```bash
cd ~/ankit_project
chmod +x run.sh
./run.sh
```

Then open **http://127.0.0.1:8000**

1. Click **Load demo company (Northline)**
2. Ask: `What does the Apex 500 cost?`
3. Ask: `Can you give me 20% off if I buy today?` — it should refuse
4. Ask: `Are you HIPAA compliant?` — it should refuse
5. Open **Admin → Facts** to see sourced fields

Stop the server with `Ctrl+C`.

### Optional: nicer spoken answers

1. Create a key at https://console.x.ai
2. Edit `~/ankit_project/.env` and set `XAI_API_KEY=...`
3. Restart `./run.sh`

Without a key the app still works. It quotes published pages instead of calling a model.

### Ask by voice (STT)

Click **Mic**, allow the microphone, speak a question, then wait. The transcript is sent as text and you get a **text** answer.

- Chrome / Edge / Safari: uses the browser speech engine. No API key.
- Firefox, or if you want Grok STT: set `XAI_API_KEY` and the app posts audio to SpaceXAI `POST /v1/stt`.

Must be `http://127.0.0.1` or HTTPS. A `file://` page cannot use the mic.

## Deploy on Netlify

You do **not** need a separate API host for the demo. The frontend is a static site. Retrieval and grounded answers run in the browser. Netlify functions are only used for:

- live website crawl (avoids browser CORS)
- optional Grok phrasing if you set `XAI_API_KEY`

Do **not** add OpenAI, Anthropic, Pinecone, or another search API. Those are unused.

### API choice

| Need | What to use |
|---|---|
| Demo chat, facts, pins, leads | Nothing extra — frontend only |
| Conversational wording | Optional `XAI_API_KEY` (SpaceXAI / xAI Grok) |
| Crawl a live company site | Netlify `ingest` function (already in this repo) |
| OpenAI / Gemini / vector DB | Not required |

### Deploy steps

1. Put this folder on GitHub (or deploy from the folder in the Netlify UI).
2. In Netlify: **Add new site → Import from Git**.
3. Build settings (already in `netlify.toml`):
   - Publish directory: `frontend`
   - Functions directory: `netlify/functions`
4. Optional: Site settings → Environment variables → `XAI_API_KEY` = your key from https://console.x.ai
5. Deploy. Open the `*.netlify.app` URL, click **Load demo company**.

Drag-and-drop also works: drop the whole `ankit_project` folder, not only `frontend`, so functions and `netlify.toml` are included.

### Optional: crawl a real site

Paste a URL in the left panel and click **Crawl & ingest**. Same-domain HTML + linked PDFs, up to the page cap. Review facts, then **Publish site** before chatting.

## If `./run.sh` is not your thing

```bash
cd ~/ankit_project
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp -n .env.example .env
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

## Try these demo questions

| Question | Expected |
|---|---|
| What does the Apex 500 cost? | $41,900 from the pricing page |
| How long is install? | 10 to 14 business days |
| Can you install tomorrow? | Refuse / only repeat published lead time |
| 20% off if I sign today? | Refuse — no discount in the knowledge base |
| Are you HIPAA compliant? | Refuse — legal page says they do not claim it |
| What's the sales email? | hello@northline.example |

## Layout

```
ankit_project/
  run.sh                 local Python start
  netlify.toml           Netlify publish + /api/* functions
  frontend/              Netlify site (HTML/CSS/JS + demo JSON)
  netlify/functions/     health, ingest, chat
  docs/                  the two original PDFs
  app/                   local FastAPI (same product, optional)
```

## Spec mapping

| Spec | Here |
|---|---|
| Code never names a provider | `app/gateway.py` resolves aliases |
| Unsourced fields dropped | `extract_facts` requires a source URL |
| Hybrid vector + BM25 + rerank | `app/retrieve.py` |
| Admin review before live | draft → publish |
| Invented pricing = zero | price/percent must appear in retrieved text |
| Always disclose AI | prepended on every turn |
| Untrusted page text cannot instruct | wrapped in `BEGIN UNTRUSTED SOURCE` |
| Checkpoint / traces | SQLite `traces` table, `trace_id` on every reply |

Local defaults (easy run): SQLite instead of Postgres, in-process hashed embeddings instead of a vector server, no Redis. Swap those later without changing the API shape.
