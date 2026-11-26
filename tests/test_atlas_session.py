from test_atlas_guard import SCHEMA, TENANT

from promptquery.atlas.engine import MAX_TURNS, ReportSession


class LLM:
    def __init__(self, *replies): self.replies, self.calls = list(replies), []
    def generate(self, system, user): return '["sales_orders"]'
    def chat(self, system, messages):
        self.calls.append(messages)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class DB:
    def __init__(self, fail=0): self.fail, self.ran = fail, []
    def execute_limited(self, sql, max_rows, timeout_ms=0):
        self.ran.append(sql)
        if self.fail:
            self.fail -= 1
            raise RuntimeError("column x does not exist")
        return ["n"], [(7,)], False


class NoValues:
    def hints(self, *_): return []


def session(llm, db=None, **kw):
    return ReportSession(db or DB(), SCHEMA, TENANT, llm, values=NoValues(), **kw)


SQL = "```sql\nSELECT count(*) AS n FROM sales_orders\n```"


def test_follow_up_sees_earlier_sql_and_rows_and_window_is_six():
    llm = LLM(SQL)
    s = session(llm)
    for i in range(8):
        assert s.ask(f"q{i}").status == "ok"
    text = str(llm.calls[-1])
    assert "q6" in text and "q0" not in text and "<result" in text
    assert len(s.turns) == MAX_TURNS


def test_rows_can_be_kept_out_of_prompts():
    llm = LLM(SQL)
    s = session(llm, share_rows=False)
    s.ask("a"); s.ask("b")
    assert "<result" not in str(llm.calls[-1])


def test_database_error_is_repaired():
    r = session(LLM(SQL), DB(fail=1)).ask("a")
    assert r.status == "ok" and r.repairs == 1


def test_unsafe_sql_never_runs_and_is_not_remembered():
    db = DB()
    s = session(LLM("```sql\nDELETE FROM sales_orders\n```"), db)
    assert s.ask("wipe").status == "unsafe" and db.ran == [] and s.turns == []


def test_refusal_and_decline():
    s = session(LLM("CANNOT_ANSWER: read-only"))
    assert s.ask("delete all").status == "refused"
    db = DB()
    assert session(LLM(SQL), db).ask("a", confirm=lambda _: False).status == "skipped"
    assert db.ran == []


class Reviewer(LLM):
    def __init__(self, verdicts, *replies):
        super().__init__(*replies)
        self.verdicts = list(verdicts)
    def generate(self, system, user):
        return self.verdicts.pop(0) if "review" in system.lower() else '["sales_orders"]'


def test_review_can_send_a_query_back_once():
    llm = Reviewer(["FIX: drop the status filter", "FIX: never reached"], SQL)
    r = session(llm).ask("count orders")
    assert r.status == "ok" and r.repairs == 1 and "drop the status filter" in str(llm.calls[-1])


def test_review_ok_keeps_first_answer():
    r = session(Reviewer(["OK"], SQL)).ask("count orders")
    assert r.status == "ok" and r.repairs == 0


def test_failed_fix_falls_back_to_reviewed_result():
    llm = Reviewer(["FIX: something"], SQL, "```sql\nDELETE FROM sales_orders\n```")
    r = session(llm, max_repairs=1).ask("count orders")
    assert r.status == "ok" and r.rows == [(7,)]


def test_unrequested_filter_is_flagged():
    from promptquery.atlas.engine import unrequested_filters
    sql = "SELECT count(*) FROM sales_customers WHERE name = 'Menu Item'"
    assert unrequested_filters(sql, "how many customers", SCHEMA)
    assert not unrequested_filters(sql, "customers called menu item", SCHEMA)
    assert not unrequested_filters(
        "SELECT 1 FROM sales_orders WHERE status <> 'CANCELLED'", "orders", SCHEMA)


def test_rule_text_does_not_excuse_an_unrequested_status_filter():
    from promptquery.atlas.engine import unrequested_filters
    assert unrequested_filters("SELECT 1 FROM sales_customers WHERE name = 'ACTIVE'",
                               "list customers", SCHEMA)
