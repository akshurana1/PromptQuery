# Atlas reporting: setup and use

Requires Python 3.10+, an Atlas database (PostgreSQL 16, migrated), and one model provider.

## 1. Atlas

In the `atlas-erp` checkout: `docker compose up --build` starts Postgres and seeds demo tenants.

## 2. Install

```bash
python3.11 -m venv .venv && . .venv/bin/activate
pip install -e '.[dev,openai]'
```

## 3. Configure

```bash
export ATLAS_DATABASE_URL=postgresql://USER:PASSWORD@localhost:5432/atlas
export ATLAS_TENANT=acme
export ATLAS_REPORT_MODEL=ollama/qwen3-coder:30b   # or anthropic/<model>, openai/<model>
```

Hosted providers also need `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`. Hosted models receive schema
text, matching master-data names, and up to eight rows per turn.

Use a database role with SELECT only. `postgresql+asyncpg://` URLs are accepted.

## 4. Run

```bash
atlas-report
atlas-report -q "Sales by month" -q "Only Northwind" -q "Add the order count"
atlas-report -q "Receivables aging" --out csv
```

In the prompt, `/new` starts a new conversation and `/exit` quits. Options: `atlas-report --help`.

## 5. Test

```bash
pytest
python -m eval.atlas.run "$ATLAS_DATABASE_URL" --split dev --model "$ATLAS_REPORT_MODEL"
```

Design: [ARCHITECTURE.md](ARCHITECTURE.md). Assumptions, limits and results: [TESTING.md](TESTING.md).
