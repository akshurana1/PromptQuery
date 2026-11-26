"""Deterministic SQL guard. The model is never trusted with access control.

1. Parse: exactly one read-only query.
2. Allowlist tables and functions.
3. Rewrite every base table into a subquery that projects only permitted columns and pins
   tenant_id. Forbidden columns therefore do not exist as far as the query is concerned.
"""
from __future__ import annotations

import uuid

import sqlglot
from sqlglot import exp

from ..safety import UnsafeQuery, validate_select_only
from ..schema import Schema
from .catalog import BLOCKED_TABLES, GLOBAL_TABLES

# Functions sqlglot does not model. Anything else unknown is refused: helpers such as
# query_to_xml() or dblink() run SQL text and would bypass the rewrite.
ALLOWED_FUNCTIONS = frozenset("""
    age date_part to_char to_date to_number to_timestamp make_date make_interval justify_days
    percentile_cont percentile_disc mode width_bucket string_agg array_agg bool_and bool_or every
    generate_series num_nonnulls concat concat_ws initcap btrim ltrim rtrim split_part regexp_replace
    left right lpad rpad strpos position replace reverse translate trunc div mod power sqrt
    ceil ceiling floor round abs sign greatest least coalesce nullif unnest cardinality
    array_length array_to_string date_trunc isfinite cume_dist percent_rank ntile rank dense_rank
    row_number lag lead first_value last_value nth_value stddev stddev_pop stddev_samp variance
    var_pop var_samp corr json_agg jsonb_agg json_build_object jsonb_build_object
    grouping extract now statement_timestamp clock_timestamp
""".split())

_FORBIDDEN = (exp.Into, exp.Lock, exp.Command, exp.TableSample)


def _is_cte_ref(table: exp.Table, cte_names: set[str]) -> bool:
    return not table.db and table.name.lower() in cte_names


def secure_sql(sql: str, schema: Schema, tenant_id: str) -> str:
    """Validate `sql` and return the tenant-scoped, column-restricted query to execute."""
    tenant = str(uuid.UUID(str(tenant_id)))  # also proves it is safe to inline
    validate_select_only(sql)
    tree = sqlglot.parse_one(sql, read="postgres")
    for node_type in _FORBIDDEN:
        if tree.find(node_type):
            raise UnsafeQuery(f"{node_type.__name__} is not allowed")
    for fn in tree.find_all(exp.Anonymous):
        if str(fn.this).lower().strip('"') not in ALLOWED_FUNCTIONS:
            raise UnsafeQuery(f"function {fn.this!r} is not allowed")

    by_name = {t.name: t for t in schema.tables}
    cte_names: set[str] = set()
    for cte in tree.find_all(exp.CTE):
        name = cte.alias.lower()
        # A CTE that shadows a real or system relation could smuggle it past the rewrite.
        if name in by_name or name in BLOCKED_TABLES or name.startswith("pg_"):
            raise UnsafeQuery(f"CTE name {name!r} shadows a database table; rename it")
        cte_names.add(name)

    for table in list(tree.find_all(exp.Table)):
        if isinstance(table.this, exp.Func):
            continue  # set-returning function, vetted above
        if _is_cte_ref(table, cte_names):
            continue
        name = table.name
        if table.catalog or (table.db and table.db != "public") or name not in by_name:
            raise UnsafeQuery(f"table {table.sql(dialect='postgres')!r} is not available")
        if table.args.get("joins") or table.args.get("only") or table.args.get("laterals"):
            raise UnsafeQuery("use plain JOIN syntax without parenthesised table joins")
        alias = table.args.get("alias") or exp.TableAlias(this=exp.to_identifier(name))
        columns = ", ".join(f'"{c.name}"' for c in by_name[name].columns)
        where = "" if name in GLOBAL_TABLES else f" WHERE tenant_id = '{tenant}'::uuid"
        inner = sqlglot.parse_one(f'SELECT {columns} FROM public."{name}"{where}',
                                  read="postgres")
        table.replace(exp.Subquery(this=inner, alias=alias.copy()))

    for col in tree.find_all(exp.Column):
        if col.args.get("db"):
            col.set("db", None)
    return tree.sql(dialect="postgres")


def referenced_tables(sql: str, schema: Schema) -> list[str]:
    names = {t.name for t in schema.tables}
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:
        return []
    return list(dict.fromkeys(t.name for t in tree.find_all(exp.Table) if t.name in names))


def lint(sql: str, schema: Schema) -> list[str]:
    """Semantic mistakes Postgres accepts silently: bad enum literals, wrong joins, fan-out."""
    try:
        tree = sqlglot.parse_one(sql, read="postgres")
    except Exception:
        return []
    by_name = {t.name: t for t in schema.tables}
    issues: list[str] = []
    for select in tree.find_all(exp.Select):
        sources: dict[str, str] = {}
        from_ = select.args.get("from_") or select.args.get("from")
        joins = select.args.get("joins") or []
        for node in ([from_] if from_ else []) + joins:
            src = node.this
            if isinstance(src, exp.Table) and src.name in by_name:
                sources[src.alias_or_name] = src.name
        if not sources:
            continue

        def owner(col: exp.Column) -> str | None:
            if col.table:
                return sources.get(col.table)
            hits = [t for t in sources.values()
                    if any(c.name == col.name for c in by_name[t].columns)]
            return hits[0] if len(hits) == 1 else None

        def local(node: exp.Expression) -> bool:
            return node.find_ancestor(exp.Select) is select

        for cmp in select.find_all(exp.EQ, exp.NEQ, exp.In):
            if not local(cmp) or not isinstance(cmp.this, exp.Column):
                continue
            table = owner(cmp.this)
            if not table:
                continue
            column = next((c for c in by_name[table].columns if c.name == cmp.this.name), None)
            values = cmp.expressions if isinstance(cmp, exp.In) else [cmp.expression]
            if column and column.enum_values:
                for v in values:
                    if isinstance(v, exp.Literal) and v.is_string \
                            and v.name not in column.enum_values:
                        issues.append(f"{table}.{column.name} can never be '{v.name}'; legal "
                                      f"values: {', '.join(column.enum_values)}")
            if isinstance(cmp, exp.EQ) and isinstance(cmp.expression, exp.Column):
                right_t = owner(cmp.expression)
                right = next((c for c in by_name[right_t].columns
                              if c.name == cmp.expression.name), None) if right_t else None
                if column and right and column.data_type == right.data_type == "uuid" \
                        and table != right_t:
                    pair = {(table, column.name), (right_t, right.name)}
                    known = any(
                        {(a, fk.column), (fk.referenced_table, fk.referenced_column)} == pair
                        for a in (table, right_t) for fk in by_name[a].foreign_keys)
                    shared = column.name == right.name and any(
                        fk.column == column.name for fk in by_name[table].foreign_keys)
                    poly = "partner_id" in (column.name, right.name)
                    doc = "document" in column.name + right.name or "doc_id" in (
                        column.name, right.name)
                    if not (known or shared or poly or doc):
                        issues.append(f"join {table}.{column.name} = {right_t}.{right.name} is not "
                                      "a relationship in the schema")

        # Fan-out: aggregating a parent's measure after joining one of its child tables.
        tables = set(sources.values())
        for agg in select.find_all(exp.Sum, exp.Avg):
            if not local(agg) or agg.find(exp.Distinct) or agg.find_ancestor(exp.Window):
                continue
            owners = {owner(c) for c in agg.find_all(exp.Column)} - {None}
            if len(owners) != 1:
                continue
            parent = owners.pop()
            for child in tables - {parent}:
                if any(fk.referenced_table == parent and fk.column not in _SHARED
                       for fk in by_name[child].foreign_keys) \
                        and _joined(select, sources, child, parent, by_name):
                    issues.append(f"{agg.sql(dialect='postgres')} repeats {parent} rows because "
                                  f"{child} has many rows per {parent}; aggregate {parent} "
                                  "separately (subquery/CTE) or use the child's own amount column")
    return list(dict.fromkeys(issues))


_SHARED = frozenset({"parent_id", "manager_id"})


def _joined(select, sources, child, parent, by_name) -> bool:
    fks = {fk.column for fk in by_name[child].foreign_keys if fk.referenced_table == parent}
    for eq in select.find_all(exp.EQ):
        a, b = eq.this, eq.expression
        if not (isinstance(a, exp.Column) and isinstance(b, exp.Column)):
            continue
        for x, y in ((a, b), (b, a)):
            if sources.get(x.table) == child and x.name in fks \
                    and sources.get(y.table) == parent and y.name == "id":
                return True
    return False
