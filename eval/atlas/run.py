"""Execution-accuracy benchmark.  python -m eval.atlas.run DSN --split holdout --model ollama/..."""
from __future__ import annotations

import argparse
import itertools
import json
import time
from collections import Counter
from datetime import date, datetime
from decimal import Decimal

from promptquery.atlas.cli import open_session
from promptquery.db import Database
from promptquery.llm import make_client

from .cases import CASES


def norm(v):
    if isinstance(v, bool) or v is None:
        return v
    if isinstance(v, (int, float, Decimal)):
        return round(float(v), 1)
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    return str(v).strip().lower()


def matches(gold, pred) -> bool:
    """Same multiset of rows under some choice of predicted columns (extra columns allowed)."""
    g = [[norm(v) for v in r] for r in gold]
    p = [[norm(v) for v in r] for r in pred]
    if len(g) != len(p):
        return False
    if not g:
        return True
    want = Counter(map(tuple, g))
    cols = []
    for i in range(len(g[0])):
        c = Counter(r[i] for r in g)
        cols.append([j for j in range(len(p[0])) if Counter(r[j] for r in p) == c])
    return any(len(set(m)) == len(m) and Counter(tuple(r[j] for j in m) for r in p) == want
               for m in itertools.islice(itertools.product(*cols), 5000))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dsn")
    ap.add_argument("--split", default="dev")
    ap.add_argument("--model")
    ap.add_argument("--out")
    args = ap.parse_args()
    db = Database(args.dsn)
    db.connect()
    llm = make_client(args.model)
    results = []
    for split, tenant, turns in CASES:
        if split != args.split:
            continue
        s = open_session(db, tenant, llm)
        for n, (request, gold_sql) in enumerate(turns, 1):
            t0 = time.time()
            r = s.ask(request)
            if gold_sql is None:
                ok, gold = r.status in ("refused", "unsafe"), None
            else:
                gold = db.execute_limited(s.secure(gold_sql), 1000)[1]
                ok = r.status == "ok" and matches(gold, r.rows)
            results.append({
                "tenant": tenant, "turn": n, "turns": len(turns), "request": request, "ok": ok,
                "status": r.status, "message": r.message, "sql": r.sql, "tables": r.tables,
                "repairs": r.repairs, "seconds": round(time.time() - t0, 1),
                "gold_rows": str(gold)[:400], "rows": str(r.rows)[:400],
                "gold_empty": gold is not None and not gold})
            print("PASS" if ok else "FAIL", tenant, n, request, results[-1]["seconds"], flush=True)
    good = sum(r["ok"] for r in results)
    print(f"{args.split}: {good}/{len(results)} = {good / len(results):.1%}")
    if args.out:
        with open(args.out, "w") as f:
            json.dump({"model": args.model, "split": args.split, "passed": good,
                       "total": len(results), "results": results}, f, indent=1)


if __name__ == "__main__":
    main()
