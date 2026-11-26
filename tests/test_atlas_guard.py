import pytest

from promptquery.atlas.catalog import enrich
from promptquery.atlas.guard import lint, secure_sql
from promptquery.safety import UnsafeQuery
from promptquery.schema import Column, ForeignKey, Schema, Table

TENANT = "11111111-1111-1111-1111-111111111111"


def col(name, kind="text"):
    return Column(name, kind, True, name == "id")


RAW = Schema([
    Table("public", "adm_tenants", None, [col("id", "uuid"), col("slug")]),
    Table("public", "core_api_keys", None, [col("id", "uuid"), col("tenant_id", "uuid")]),
    Table("public", "core_users", None,
          [col("id", "uuid"), col("tenant_id", "uuid"), col("email"), col("password_hash")]),
    Table("public", "hr_employees", None,
          [col("id", "uuid"), col("tenant_id", "uuid"), col("first_name"), col("base_salary"),
           col("national_id")]),
    Table("public", "sales_customers", None,
          [col("id", "uuid"), col("tenant_id", "uuid"), col("name")]),
    Table("public", "sales_orders", None,
          [col("id", "uuid"), col("tenant_id", "uuid"), col("customer_id", "uuid"),
           col("status"), col("total_amount", "numeric")],
          [ForeignKey("customer_id", "public", "sales_customers", "id")]),
    Table("public", "sales_order_lines", None,
          [col("id", "uuid"), col("tenant_id", "uuid"), col("order_id", "uuid"),
           col("line_amount", "numeric")],
          [ForeignKey("order_id", "public", "sales_orders", "id")]),
])
SCHEMA = enrich(RAW)


def secure(sql):
    return secure_sql(sql, SCHEMA, TENANT)


@pytest.mark.parametrize("sql,count", [
    ("SELECT * FROM sales_orders", 1),
    ("SELECT o.id FROM sales_orders o JOIN sales_customers c ON c.id = o.customer_id", 2),
    ("WITH x AS (SELECT * FROM sales_orders) SELECT * FROM x", 1),
    ("SELECT 1 FROM sales_orders UNION SELECT 2 FROM sales_customers", 2),
    ("SELECT name FROM sales_customers c WHERE NOT EXISTS "
     "(SELECT 1 FROM sales_orders o WHERE o.customer_id = c.id)", 2),
    ("SELECT x.n FROM sales_customers c, LATERAL "
     "(SELECT count(*) n FROM sales_orders o WHERE o.customer_id = c.id) x", 2),
    ("SELECT id FROM public.sales_orders", 1),
])
def test_every_base_table_is_pinned_to_the_tenant(sql, count):
    assert secure(sql).count(TENANT) == count


def test_sensitive_columns_do_not_survive():
    out = secure("SELECT * FROM hr_employees") + secure("SELECT * FROM core_users")
    assert not any(c in out for c in ("national_id", "base_salary", "password_hash"))
    opened = secure_sql("SELECT * FROM hr_employees", enrich(RAW, allow_compensation=True), TENANT)
    assert "base_salary" in opened and "national_id" not in opened


@pytest.mark.parametrize("sql", [
    "DELETE FROM sales_orders",
    "SELECT 1; DROP TABLE sales_orders",
    "WITH d AS (DELETE FROM sales_orders RETURNING *) SELECT * FROM d",
    "SELECT * INTO stolen FROM sales_orders",
    "SELECT * FROM sales_orders FOR UPDATE",
    "SELECT * FROM adm_tenants",
    "SELECT * FROM core_api_keys",
    "SELECT * FROM pg_catalog.pg_authid",
    "SELECT * FROM pg_shadow",
    "SELECT * FROM information_schema.tables",
    "SELECT query_to_xml('select * from core_users', true, true, '')",
    "SELECT pg_catalog.query_to_xml('select 1', true, true, '')",
    "SELECT \"query_to_xml\"('select 1', true, true, '')",
    "SELECT * FROM dblink('x', 'select 1') AS t(a int)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT pg_sleep(100)",
    "SELECT set_config('transaction_read_only', 'off', false)",
    "WITH sales_orders AS (SELECT * FROM sales_orders) SELECT * FROM sales_orders",
    "SELECT * FROM (WITH core_api_keys AS (SELECT 1) SELECT 1) q, core_api_keys",
    "SELECT * FROM (WITH pg_shadow AS (SELECT 1) SELECT 1) q, pg_shadow",
    "SELECT * FROM (sales_orders o JOIN sales_customers c ON true)",
    "TABLE adm_tenants",
    "",
])
def test_rejects(sql):
    with pytest.raises(UnsafeQuery):
        secure(sql)


def test_tenant_id_must_be_a_uuid():
    with pytest.raises(ValueError):
        secure_sql("SELECT 1", SCHEMA, "x' OR '1'='1")


def test_lint_flags_fan_out_and_bad_literals():
    fan = ("SELECT SUM(o.total_amount) FROM sales_orders o "
           "JOIN sales_order_lines l ON l.order_id = o.id")
    assert any("repeats" in i for i in lint(fan, SCHEMA))
    assert any("PAID" in i for i in lint("SELECT 1 FROM sales_orders WHERE status = 'PAID'", SCHEMA))
    ok = ("SELECT c.name, SUM(o.total_amount) FROM sales_orders o "
          "JOIN sales_customers c ON c.id = o.customer_id GROUP BY 1")
    assert lint(ok, SCHEMA) == []
