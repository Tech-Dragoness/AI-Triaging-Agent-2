# Support Triage Agent – `code/`

Terminal-based AI agent for the HackerRank Orchestrate hackathon.  
Triages support tickets across **HackerRank**, **Claude**, and **Visa** using only the provided corpus.

---

## Architecture

```
support ticket (CSV row)
        │
        ▼
┌──────────────────────┐
│  classifier.py       │  Rule-based pre-analysis
│  - detect company    │  (no LLM, no network)
│  - escalation flags  │
│  - request_type hint │
└────────┬─────────────┘
         │
         ▼
┌──────────────────────┐
│  retriever.py        │  TF-IDF keyword search
│  - corpus indexed    │  over ~800 markdown docs
│  - company-boosted   │  (no network, no embeddings API)
│  - top-k docs        │
└────────┬─────────────┘
         │
         ▼
┌──────────────────────┐
│  agent.py            │  Google Gemini (free tier)
│  - grounded prompt   │  JSON structured output
│  - safety overrides  │
└────────┬─────────────┘
         │
         ▼
    output.csv
```

**Key design decisions:**

- **No vector DB / embeddings API needed** — TF-IDF retrieval over the local corpus is fast, deterministic, and requires zero setup beyond Python.
- **Two-stage routing** — rules fire first (escalate fraud/invalid/out-of-scope immediately), LLM only runs for ambiguous cases. This reduces hallucination risk.
- **Company-boosted retrieval** — when the company is known, retrieval scores for that company's docs are multiplied ×2.5 so the LLM always sees on-topic context.
- **Structured output prompt** — the LLM is instructed to return only a JSON object; `_parse_response` extracts it robustly even if the model wraps it in prose.
- **Safety overrides** — if the classifier flagged `invalid` and the LLM still tried to reply, the code forces `escalated`.
- **Multi-key rotation** — supports up to 5 free-tier Gemini API keys (`GEMINI_API_KEY`, `GEMINI_API_KEY_2`, …) with automatic fallback across models (`gemini-2.5-flash` → `gemini-2.5-flash-lite`).

---

## Setup

### Requirements

- Python 3.11+
- A Google Gemini API key (free tier works — get one at https://aistudio.google.com/)

### Install dependencies

```bash
cd code
pip install google-genai pandas
```

### Set your API key

Create a `.env` file inside the `code/` directory:

```
GEMINI_API_KEY=AIza...
# Optional extra free-tier keys for higher throughput:
GEMINI_API_KEY_2=AIza...
GEMINI_API_KEY_3=AIza...
```

Or set it as an environment variable:

**Windows (Command Prompt):**
```cmd
set GEMINI_API_KEY=AIza...
```

**Windows (PowerShell):**
```powershell
$env:GEMINI_API_KEY="AIza..."
```

**macOS / Linux:**
```bash
export GEMINI_API_KEY=AIza...
```

---

## Run

From inside the `code/` directory:

```bash
python main.py
```

This will:
1. Load all `~800` markdown docs from `../data/`
2. Build a TF-IDF index
3. Process every row in `../support_tickets/support_tickets.csv`
4. Write predictions to `../support_tickets/output.csv`

### Custom paths

```bash
python main.py \
  --input  ../support_tickets/support_tickets.csv \
  --output ../support_tickets/output.csv \
  --data-dir ../data \
  --top-k 5
```

---

## Smoke-testing your API key

```bash
python test_key.py
```

This lists all available Gemini models on your key and runs a quick sanity call. It will also tell you which model string to confirm in `agent.py`.

---

## File structure

```
code/
├── main.py          # Entry point — orchestrates the pipeline
├── corpus.py        # Walks data/ and loads all markdown docs
├── retriever.py     # TF-IDF retrieval engine
├── classifier.py    # Rule-based pre-classification (escalation, company, type)
├── agent.py         # LLM call + structured output parsing (Google Gemini)
├── test_key.py      # Smoke test for Gemini API key + model detection
└── README.md        # This file
```

---

## Output columns

| Column         | Values                                                  |
|----------------|---------------------------------------------------------|
| `status`       | `replied` / `escalated`                                 |
| `product_area` | e.g. `Account Management`, `Fraud Protection`, ...      |
| `response`     | User-facing answer grounded in corpus                   |
| `justification`| 1-2 sentence routing explanation                        |
| `request_type` | `product_issue` / `feature_request` / `bug` / `invalid` |