# Atlas reporting: architecture

## Approach

The prototype (PromptQuery 0.3) is a single-shot Postgres text-to-SQL CLI. This work keeps its
introspection, retrieval and provider layers, fixes what breaks on Atlas, and adds
`promptquery.atlas`. The model proposes SQL. Deterministic code decides what may run.

```
request + last 6 turns -> TableLinker -> prompt (schema, rules, value hints, history)
   -> LLM -> SQL guard -> lint -> READ ONLY execution -> review -> result, remembered as a turn
                 ^___________ up to 3 repair rounds ___________|
```

## What was wrong with the prototype on Atlas

| Finding | Consequence | Change |
|---|---|---|
| Composite FKs `(tenant_id, x_id)` were split | `tenant_id` offered as a join; every table adjacent | Tenant half dropped (`schema.py`) |
| About 100 cross-module references have no FK | No join path from orders to items, bills to vendors, ... | Logical FKs (`catalog.py`) |
| No enums or comments in the database | Invented status values | Enums from Atlas source, table descriptions |
| No tenant isolation | Reports mix tenants | Tenant rewrite (`guard.py`) |
| Password hashes and masked HR fields readable | Data leak | Column projection |
| Function denylist | `query_to_xml('...')` runs arbitrary SQL text | Function allowlist |
| No conversation memory | Follow-ups fail | `ReportSession` |
| Repair only on database errors | Valid but wrong SQL accepted | Lint with repair |
| All rows fetched | Memory risk | Row cap and timeout |

## Table selection

The model picks from a one-line listing of every visible table. TF-IDF with ERP synonyms and tables
used by earlier turns are added. Breadth-first search adds bridge tables, and direct FK parents add
the masters that hold names. Without a usable selector reply, lexical ranking still works.

## Joins

Real and logical FKs are listed as `FK child.column -> parent(id)`. `lint` flags UUID joins that are
not in that graph and SUM/AVG over a parent row multiplied by its child table.

## SQL generation

The prompt carries only selected tables, the business rules for those tables (open orders,
receivables, GL signs, inventory value; taken from Atlas's own service code), legal enum values, the
current date, and matching master-data values ("Northwind" -> `Northwind Traders`).

## Validation and database safety

1. One parsed SELECT; no DML, DDL, INTO, locks or multiple statements.
2. Table and function allowlists; system catalogs refused; CTEs cannot shadow tables.
3. Every base table becomes `(SELECT <allowed columns> FROM t WHERE tenant_id = '<uuid>')`. The model
   never writes the tenant filter, so it cannot omit it.
4. Explicit READ ONLY transaction, always rolled back; 30 s timeout; row cap.
5. A second-opinion review checks each executed query for unrequested filters, wrong follow-up
   context, sign and grain errors, and missing columns. A deterministic check also flags string
   filters the user never mentioned.
6. Lint findings, review findings, refusals by the guard and database errors go back for repair
   (at most 3 rounds). If a fix fails, the last valid result is kept. Repaired SQL passes
   the same checks. Empty results are not "repaired".

## Conversational context

Each turn stores the request, its original SQL, and result rows. The next prompt replays up to six
turns with eight rows each, marked as data. The model writes a standalone query, so nothing depends
on temp tables. Failed, refused or declined turns are not remembered. `--no-share-rows` keeps
results out of prompts.
