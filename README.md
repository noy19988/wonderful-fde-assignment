# Airport Investment Intelligence Agent

A chat agent that helps analysts find US airports where terminal expansion would be most profitable, based on growth in flights and passengers. It uses public FAA, BTS and OpenStreetMap data, a deterministic scoring method, and Claude for understanding questions and explaining answers.

- **Backend** (`backend/`): FastAPI server with the data layer, the scoring engine and the agent.
- **Frontend** (`frontend/`): Streamlit chat page.
- **Design document** (scoring methodology, tradeoffs, use of AI): [docs/DESIGN.md](docs/DESIGN.md)

## Setup (once)

```bash
cp .env.example .env          # then put your Anthropic API key in .env
python3.12 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements.txt
python3.12 -m venv frontend/.venv && frontend/.venv/bin/pip install -r frontend/requirements.txt
backend/.venv/bin/python backend/refresh_data.py   # downloads the public data (a few minutes)
```

## Run

In two terminals:

```bash
backend/.venv/bin/python backend/main.py                   # http://127.0.0.1:8010
frontend/.venv/bin/streamlit run frontend/chat_page.py     # http://localhost:8501
```

Ask by typing, or press the microphone in the chat box to ask by voice. Speech is transcribed locally by an open-source Whisper model, downloaded automatically (about 500 MB) the first time it is used.

## Verification

```bash
cd backend && .venv/bin/python -m pytest                # unit tests, data quality checks, hand calculation (no LLM)
cd backend && .venv/bin/python sensitivity_analysis.py  # how stable the ranking is when weights change
cd backend && .venv/bin/python evaluate_agent.py        # runs the agent on 10 questions (calls Claude, small cost)
```

The latest agent evaluation report is in [docs/AGENT_EVALUATION.md](docs/AGENT_EVALUATION.md).
