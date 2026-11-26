# Atlas reporting: testing, assumptions and limits

## How it was tested

**Environment.** Atlas (`Taha-Mahmoodi/atlas-erp` at `b118df2`) migrated to head (53 migrations) on
PostgreSQL 16.15 and seeded with its own `seed.py` through its API: 7 tenants, 124 queryable
tables. Model: `ollama/qwen3-coder:30b`, local, temperature 0.

**Unit tests (no database, no model): `pytest`, 102 passed.** They cover:
- tenant pinning of every base table, including in CTEs, subqueries, LATERAL and UNION
- removal of masked and secret columns
- rejection of DML, `SELECT INTO`, locks, multiple statements, system catalogs, blocked tables,
  `query_to_xml`, `dblink`, `pg_read_file`, `set_config`, and CTEs that shadow real or blocked
  relations
- lint checks
- the six-turn memory window, row sharing off, repair, refusal, and declined runs

**Catalog check.** Every inferred relationship resolves in the seeded data with zero orphans. Every
status value in the data is in the declared lists, and every declared list was compared with
Atlas's Python enums.

**Execution accuracy: `eval/atlas/`.** 106 requests across 6 tenants, in three sets:
- dev (27): used for tuning
- holdout (43): written with dev, scored once, then used for diagnosis
- holdout2 (36): written after that and scored once, with no tuning

Each set includes six-turn conversations and requests that must be refused. A request passes when
it runs and returns the gold rows. Row order and extra columns are ignored, and numbers are compared
to one decimal place.

| Run (local `qwen3-coder:30b`) | Code version | Passed | Accuracy |
|---|---|---:|---:|
| dev | base pipeline | 25/27 | 92.6% |
| holdout | + two rule fixes | 38/43 | 88.4% |
| dev | same | 24/27 | 88.9% |
| dev | + review step, filter check | 24/27 | 88.9% |
| **holdout2 (unseen)** | same | **32/36** | **88.9%** |

- All 9 refusals passed across the sets.
- Most conversation turns passed. Failures were mostly turns that kept or dropped the wrong context.
- Results are in `eval/atlas/results_*.json`.

After the last run, two bugs those failures revealed were fixed. That version is **unmeasured**:
- the unrequested-filter check exempted values that merely appear in rule text
- the generic document registry was offered for ordinary questions

**What the failures are.** Retrieval found the needed tables in every failed case. The misses are
model reasoning:
- filters nobody asked for
- a sign error on net income, despite an explicit rule
- listing rows where a total was asked for
- follow-ups that kept a breakdown or customer they should have dropped

A few are gold-strictness calls, such as a zero-hours employee, aging shown in columns, or a count
not asked for.

## Assessment against the 95% target

It is **not met with the local model**. The local model plateaus at about 89% across two unseen
sets. The review step, which uses the same model, did not raise it.

The architecture is built for a stronger model to reach the target, but that is **unmeasured**:
- schema, joins, enums and business rules are supplied deterministically
- safety does not depend on the model
- every answer is executed, linted and repaired

Any supported provider can be measured with:

```bash
python -m eval.atlas.run "$ATLAS_DATABASE_URL" --split holdout2 --model anthropic/<model>
```

The internal test scenarios are unknown. These sets are small and were written by the same author
as the prompts.

## Assumptions

- "Atlas database" means Atlas ERP's PostgreSQL schema, and a report runs for one tenant.
- Reports follow Atlas's own definitions: open orders, receivables, journal signs and inventory
  value are taken from its service code.
- Compensation is masked unless `--allow-compensation` is set. National ID, tax ID, date of birth,
  bank account, password hashes, API keys, audit and job payloads are never readable.
- "Six prompts" means a conversation window of the last six successful turns.

## Dependencies

Python 3.10+, psycopg 3, sqlglot, click, rich, prompt-toolkit. Provider: anthropic, openai
(optional), or a local Ollama server.

## Known limitations

- Enum lists and logical relationships live in `catalog.py`. A new Atlas enum value or
  cross-module column needs an edit, though the catalog check script catches drift.
- Accuracy is below target on the local model (about 89%). The review step adds one model call
  per request (`--no-review` skips it). Expect 15–60 s per request on a laptop.
- Hosted providers receive schema text, matched master-data values, and up to eight result rows
  per turn (`--no-share-rows` stops the rows).
- The tenant filter is enforced by the query rewrite. A SELECT-only database role is still
  recommended as defence in depth.
- Industry templates may rename labels in the UI. Requests that use renamed labels rely on the
  model to map them.
- Seed data is small (3 customers per tenant), so some wrong queries can return the right rows by
  coincidence.
