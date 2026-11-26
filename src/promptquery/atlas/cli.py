"""`atlas-report`: conversational, tenant-scoped reporting over an Atlas ERP database."""
from __future__ import annotations

import sys
from datetime import date

import click
from rich.console import Console

from ..cli import OutputFormat, _redact, format_rows
from ..db import Database
from ..llm import LLMError, make_client
from ..render import render_results, render_sql
from ..schema import introspect
from .catalog import enrich
from .engine import ReportSession


def normalize_dsn(dsn: str) -> str:
    return dsn.replace("postgresql+asyncpg://", "postgresql://", 1)


def resolve_tenant(db: Database, slug: str | None) -> tuple[str, str]:
    tenants = db.fetch_dicts("SELECT id, slug FROM public.adm_tenants WHERE is_active ORDER BY slug")
    if slug is None and len(tenants) == 1:
        return str(tenants[0]["id"]), tenants[0]["slug"]
    for t in tenants:
        if t["slug"] == slug:
            return str(t["id"]), t["slug"]
    raise click.ClickException(
        "choose a tenant with --tenant: " + ", ".join(t["slug"] for t in tenants))


def open_session(db: Database, tenant: str | None, llm, *, allow_compensation=False, **kw):
    tenant_id, _ = resolve_tenant(db, tenant)
    schema = enrich(introspect(db), allow_compensation=allow_compensation)
    return ReportSession(db, schema, tenant_id, llm, **kw)


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.argument("dsn", envvar="ATLAS_DATABASE_URL")
@click.option("--tenant", envvar="ATLAS_TENANT", help="Tenant slug. Required if there are several.")
@click.option("--model", envvar="ATLAS_REPORT_MODEL",
              help="e.g. anthropic/<model>, openai/<model>, ollama/qwen3-coder:30b")
@click.option("--selector-model", help="Cheaper model for table selection.")
@click.option("-q", "--query", "queries", multiple=True,
              help="Ask and exit. Repeat for a multi-turn conversation.")
@click.option("--out", type=click.Choice(["table", "json", "csv"]), default="table")
@click.option("--max-rows", default=1000, show_default=True)
@click.option("--max-repair", default=3, show_default=True)
@click.option("--allow-compensation", is_flag=True, help="Permit salary and pay columns.")
@click.option("--no-share-rows", is_flag=True, help="Keep result rows out of LLM prompts.")
@click.option("--no-review", is_flag=True, help="Skip the second-opinion check (faster).")
@click.option("-y", "--yes", is_flag=True, help="Run without confirming (implied by -q).")
def main(dsn, tenant, model, selector_model, queries, out, max_rows, max_repair,
         allow_compensation, no_share_rows, no_review, yes):
    err = Console(stderr=True)
    dsn = normalize_dsn(dsn)
    try:
        llm = make_client(model)
        selector = make_client(selector_model) if selector_model else None
    except LLMError as e:
        raise click.ClickException(str(e))
    try:
        db = Database(dsn)
        db.connect()
    except Exception as e:
        raise click.ClickException(f"connection to {_redact(dsn)} failed: {e}")
    try:
        session = open_session(db, tenant, llm, allow_compensation=allow_compensation,
                               selector_llm=selector, max_rows=max_rows, max_repairs=max_repair,
                               share_rows=not no_share_rows, review=not no_review, today=date.today())
        fmt = OutputFormat(out)
        if queries:
            code = 0
            for q in queries:
                code = max(code, _show(session.ask(q), fmt, err))
            sys.exit(code)
        _repl(session, fmt, err, yes)
    finally:
        db.close()


def _show(report, fmt: OutputFormat, err: Console) -> int:
    if report.sql:
        render_sql(err, report.sql)
    if report.status != "ok":
        err.print(f"[red]{report.status}:[/red] {report.message}")
        return {"unsafe": 2, "error": 3}.get(report.status, 1)
    if fmt is OutputFormat.TABLE:
        render_results(Console(), report.cols, report.rows)
    else:
        print(format_rows(report.cols, report.rows, fmt))
    if report.truncated:
        err.print(f"[yellow]Truncated to {len(report.rows)} rows.[/yellow]")
    return 0


def _repl(session: ReportSession, fmt: OutputFormat, err: Console, yes: bool) -> None:
    from prompt_toolkit import PromptSession
    prompt = PromptSession()
    err.print("Ask for a report. /new starts a new conversation, /exit quits.")

    def confirm(sql: str) -> bool:
        render_sql(err, sql)
        return prompt.prompt("Run? [y/N] ").strip().lower() in {"y", "yes"}

    while True:
        try:
            text = prompt.prompt(f"[{len(session.turns) + 1}] ? ").strip()
        except (KeyboardInterrupt, EOFError):
            return
        if text in {"/exit", "exit", "quit"}:
            return
        if text == "/new":
            session.reset()
        elif text:
            _show(session.ask(text, None if yes else confirm), fmt, err)


