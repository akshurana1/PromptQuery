"""Choose tables for a question: lexical + LLM vote, then close over join paths."""
from __future__ import annotations

import json
import re
from collections import deque

from ..retrieval import TfIdfRetriever, tokenize
from ..schema import Schema, Table
from .catalog import PLUMBING_TABLES, SYNONYMS

_SELECT_PROMPT = """\
You pick the tables of an ERP database needed to answer a reporting request.
Return ONLY a JSON array of 1 to 6 table names, most important first. Include line tables when
item-level detail is needed and master tables when names are shown.

{tables}"""


class TableLinker:
    def __init__(self, schema: Schema, llm=None):
        self.schema = schema
        self.llm = llm
        self.by_name = {t.name: t for t in schema.tables}
        self.retriever = TfIdfRetriever(schema)
        self._listing = "\n".join(
            f"- {t.name}" + (f": {t.comment}" if t.comment else "") for t in schema.tables
            if t.name not in PLUMBING_TABLES)
        self._graph: dict[str, set[str]] = {n: set() for n in self.by_name}
        for t in schema.tables:
            for fk in t.foreign_keys:
                if fk.referenced_table in self.by_name and fk.referenced_table != t.name \
                        and fk.referenced_table != "core_documents":
                    self._graph[t.name].add(fk.referenced_table)
                    self._graph[fk.referenced_table].add(t.name)

    def select(self, request: str, carried: list[str], limit: int = 12) -> list[Table]:
        """`carried` are tables used by earlier turns; they always stay in scope."""
        words = " ".join([request, *(SYNONYMS.get(w, "") for w in tokenize(request))])
        lexical = [t.name for t, score in self.retriever.rank(words, 4) if score > 0]
        chosen = self._ask(request)
        if not re.search(r"\bdocument|\blink|\bchain|\bpredecessor|\bsuccessor", request, re.I):
            lexical = [n for n in lexical if n not in PLUMBING_TABLES]
            chosen = [n for n in chosen if n not in PLUMBING_TABLES]
        seeds = list(dict.fromkeys([*chosen, *carried[:6], *lexical]))[:limit]
        out = list(dict.fromkeys(seeds))
        # Masters the main tables point at (names live there), then multi-hop bridges.
        anchors = list(dict.fromkeys([*chosen, *carried[:6]])) or seeds[:3]
        for anchor in anchors[1:]:
            out += [n for n in self._path(anchors[0], anchor) if n not in out]
        for name in anchors:
            for fk in self.by_name[name].foreign_keys:
                if fk.referenced_table in self.by_name and fk.referenced_table not in out \
                        and len(out) < limit + 6 and fk.referenced_table != "core_documents":
                    out.append(fk.referenced_table)
        return [self.by_name[n] for n in out]

    def _ask(self, request: str) -> list[str]:
        if self.llm is None:
            return []
        try:
            raw = self.llm.generate(_SELECT_PROMPT.format(tables=self._listing), request)
            found = json.loads(re.search(r"\[[\s\S]*?\]", raw).group(0))
        except Exception:
            return []  # lexical ranking still answers
        return [n for n in found if isinstance(n, str) and n in self.by_name][:8]

    def _path(self, a: str, b: str, max_hops: int = 3) -> list[str]:
        queue, seen = deque([[a]]), {a}
        while queue:
            path = queue.popleft()
            if path[-1] == b:
                return path
            if len(path) > max_hops:
                continue
            for n in sorted(self._graph[path[-1]]):
                if n not in seen:
                    seen.add(n)
                    queue.append([*path, n])
        return []


_VALUE_COLUMNS = [
    ("sales_customers", "name"), ("sales_customers", "customer_code"), ("proc_vendors", "name"),
    ("proc_vendors", "vendor_code"), ("inv_items", "name"), ("inv_items", "item_code"),
    ("inv_item_categories", "name"), ("inv_warehouses", "name"), ("inv_warehouses", "code"),
    ("hr_departments", "name"), ("hr_employees", "first_name"), ("hr_employees", "last_name"),
    ("ps_projects", "name"), ("ps_projects", "code"), ("fin_accounts", "name"),
    ("fin_cost_centers", "name"), ("pm_equipment", "name"), ("hr_leave_types", "name"),
    ("hsp_menu_sections", "name"), ("crm_leads", "company_name"), ("crm_leads", "source"),
]


class ValueIndex:
    """Maps words in a request to real master-data values of this tenant."""

    def __init__(self, db, schema: Schema, secure, per_column: int = 2000):
        have = {(t.name, c.name) for t in schema.tables for c in t.columns}
        self.entries: list[tuple[str, str, str]] = []
        for table, column in _VALUE_COLUMNS:
            if (table, column) not in have:
                continue
            sql = secure(f"SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL")
            _, rows, _ = db.execute_limited(sql, per_column)
            self.entries += [(table, column, str(r[0])) for r in rows]

    def hints(self, request: str, limit: int = 8) -> list[tuple[str, str, str]]:
        text = request.lower()
        words = set(re.findall(r"[a-z0-9][a-z0-9\-]+", text))
        scored = []
        for entry in self.entries:
            value = entry[2].lower()
            parts = [p for p in re.findall(r"[a-z0-9][a-z0-9\-]+", value) if len(p) > 2]
            if len(value) > 2 and re.search(rf"\b{re.escape(value)}\b", text):
                scored.append((2.0, entry))
            elif parts and parts[0] in words and parts[0] not in _GENERIC:
                scored.append((1.0, entry))
        scored.sort(key=lambda s: -s[0])
        return [e for _, e in scored[:limit]]


_GENERIC = frozenset("""sales cash cost inventory accounts finished raw work wages payroll share
 operating production salaries general service services main primary annual customer vendor item
 project new the total""".split())
