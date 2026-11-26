"""What the Atlas database does not say about itself.

Atlas ships no column comments, no enum types, and leaves cross-module references without
foreign keys. This overlay supplies them; live introspection supplies everything else, so
a migration that adds a column needs no change here.
"""
from __future__ import annotations

from dataclasses import replace

from ..schema import ForeignKey, Schema, Table

# Never queryable: credentials, other tenants, or free-form payloads that can echo masked data.
BLOCKED_TABLES = frozenset({
    "adm_tenants", "adm_tenant_settings", "alembic_version", "core_api_keys", "core_audit_log",
    "core_idempotency_keys", "core_jobs", "core_refresh_sessions",
})
BLOCKED_COLUMNS = frozenset({
    ("core_users", "password_hash"), ("core_users", "token_version"),
    ("hr_employees", "national_id"), ("hr_employees", "tax_id"),
    ("hr_employees", "bank_account"), ("hr_employees", "date_of_birth"),
})
# Mirrors Atlas's hr.employee.read_compensation masking; opt-in with --allow-compensation.
COMPENSATION_COLUMNS = frozenset({
    ("hr_employees", "base_salary"), ("hr_employees", "currency_code"),
    ("hr_payroll_run_lines", "gross_amount"), ("hr_payroll_run_lines", "tax_amount"),
    ("hr_payroll_run_lines", "net_amount"),
})
# Tables without tenant_id that hold no tenant data.
GLOBAL_TABLES = frozenset({"core_permissions"})

# Generic plumbing: offered to the model only when the request is about documents or links.
PLUMBING_TABLES = frozenset({"core_documents", "core_doc_links"})

# Bookkeeping columns that only distract the model (still blocked from nothing).
NOISE_COLUMNS = frozenset({"created_by", "updated_by", "document_id"})

_BY_COLUMN = {
    "item_id": "inv_items", "component_item_id": "inv_items", "uom_id": "inv_uoms",
    "warehouse_id": "inv_warehouses", "bin_id": "inv_bins", "customer_id": "sales_customers",
    "converted_customer_id": "sales_customers", "converted_quote_id": "sales_quotes",
    "vendor_id": "proc_vendors", "cost_center_id": "fin_cost_centers",
    "profit_center_id": "fin_profit_centers", "project_id": "ps_projects",
    "tax_code_id": "fin_tax_codes", "fiscal_period_id": "fin_fiscal_periods",
    "journal_entry_id": "fin_journal_entries", "inventory_account_id": "fin_accounts",
    "cogs_account_id": "fin_accounts", "price_difference_account_id": "fin_accounts",
    "gr_ir_account_id": "fin_accounts", "owner_employee_id": "hr_employees",
    "manager_employee_id": "hr_employees", "approved_by": "core_users",
    "decision_by": "core_users", "requested_by": "core_users", "user_id": "core_users",
    "assigned_to": "hr_employees", "source_document_id": "core_documents",
}
_BY_TABLE_COLUMN = {
    ("fin_customer_invoices", "partner_id"): "sales_customers",
    ("fin_customer_receipts", "partner_id"): "sales_customers",
    ("fin_vendor_bills", "partner_id"): "proc_vendors",
    ("fin_vendor_payments", "partner_id"): "proc_vendors",
}

_E = {  # "table.column": legal values, from the StrEnums in atlas-erp/backend/app/modules
    "sales_customers.status": "ACTIVE BLOCKED INACTIVE",
    "sales_price_lists.status": "ACTIVE INACTIVE",
    "sales_quotes.status": "DRAFT SENT ACCEPTED REJECTED EXPIRED CONVERTED CANCELLED",
    "sales_orders.status": "DRAFT CONFIRMED CREDIT_BLOCKED PARTIALLY_DELIVERED DELIVERED "
                           "INVOICED CLOSED CANCELLED",
    "sales_orders.credit_check_status": "PASSED BLOCKED RELEASED",
    "sales_deliveries.status": "DRAFT POSTED CANCELLED",
    "sales_billings.status": "DRAFT POSTED CANCELLED",
    "sales_returns.status": "DRAFT POSTED CANCELLED",
    "qm_inspection_lots.status": "OPEN ACCEPTED REJECTED CANCELLED",
    "qm_inspection_lots.disposition": "SCRAP BLOCK RETURN_TO_VENDOR",
    "ps_projects.status": "PLANNING ACTIVE CLOSED CANCELLED",
    "ps_wbs_elements.status": "OPEN CLOSED",
    "crm_leads.status": "NEW CONTACTED QUALIFIED DISQUALIFIED CONVERTED",
    "crm_opportunities.stage": "PROSPECTING QUALIFICATION PROPOSAL NEGOTIATION WON LOST",
    "crm_activities.activity_type": "CALL EMAIL MEETING TASK NOTE",
    "crm_activities.status": "OPEN COMPLETED CANCELLED",
    "mfg_production_orders.status": "DRAFT RELEASED IN_PROGRESS FINISHED CANCELLED",
    "mfg_planned_orders.order_type": "MAKE BUY",
    "mfg_planned_orders.status": "PLANNED FIRMED CONVERTED CANCELLED",
    "mfg_boms.status": "DRAFT ACTIVE INACTIVE", "mfg_routings.status": "DRAFT ACTIVE INACTIVE",
    "proc_vendors.status": "ACTIVE BLOCKED INACTIVE",
    "proc_requisitions.status": "DRAFT SUBMITTED APPROVED REJECTED CONVERTED CANCELLED",
    "proc_rfqs.status": "DRAFT SENT QUOTED CLOSED CANCELLED",
    "proc_purchase_orders.status": "DRAFT PENDING_APPROVAL APPROVED REJECTED SENT "
                                   "PARTIALLY_RECEIVED RECEIVED CLOSED CANCELLED",
    "proc_goods_receipts.status": "DRAFT POSTED CANCELLED",
    "proc_invoice_matches.status": "DRAFT MATCHED EXCEPTION POSTED CANCELLED",
    "inv_items.item_type": "STOCKED NON_STOCKED SERVICE",
    "inv_items.costing_method": "MOVING_AVERAGE FIFO", "inv_items.tracking_mode": "NONE LOT SERIAL",
    "inv_stock_moves.move_type": "RECEIPT ISSUE TRANSFER ADJUSTMENT",
    "inv_lots.status": "AVAILABLE BLOCKED CONSUMED", "inv_serials.status": "IN_STOCK ISSUED BLOCKED",
    "inv_stock_counts.status": "DRAFT COUNTING POSTED CANCELLED",
    "hr_employees.status": "ACTIVE ON_LEAVE TERMINATED",
    "hr_employees.employment_type": "FULL_TIME PART_TIME CONTRACT",
    "hr_leave_requests.status": "DRAFT SUBMITTED APPROVED REJECTED CANCELLED",
    "hr_timesheets.status": "DRAFT SUBMITTED APPROVED REJECTED",
    "hr_payroll_runs.status": "DRAFT POSTED CANCELLED",
    "fin_accounts.account_type": "ASSET LIABILITY EQUITY REVENUE EXPENSE",
    "fin_accounts.normal_balance": "DEBIT CREDIT",
    "fin_fiscal_periods.status": "OPEN CLOSED", "fin_fiscal_years.status": "OPEN CLOSED",
    "fin_journal_entries.status": "DRAFT POSTED REVERSED",
    "fin_vendor_bills.status": "DRAFT POSTED PARTIALLY_PAID PAID REVERSED",
    "fin_customer_invoices.status": "DRAFT POSTED PARTIALLY_PAID PAID REVERSED",
    "fin_vendor_payments.status": "DRAFT POSTED REVERSED",
    "fin_customer_receipts.status": "DRAFT POSTED REVERSED",
    "fin_assets.status": "DRAFT ACTIVE FULLY_DEPRECIATED",
    "pm_equipment.status": "ACTIVE INACTIVE RETIRED",
    "pm_maintenance_orders.order_type": "CORRECTIVE PREVENTIVE",
    "pm_maintenance_orders.status": "DRAFT SCHEDULED IN_PROGRESS COMPLETED CANCELLED",
    "pm_maintenance_plans.status": "ACTIVE INACTIVE",
    "hsp_menu_availability.state": "AVAILABLE LIMITED EIGHTY_SIXED",
    "hsp_order_tickets.status": "OPEN SENT_TO_KITCHEN IN_PREP READY SERVED SETTLED CANCELLED",
    "hsp_table_reservations.status": "CONFIRMED SEATED COMPLETED NO_SHOW CANCELLED",
}
ENUMS = {tuple(k.split(".")): tuple(v.split()) for k, v in _E.items()}

DESCRIPTIONS = {
    "sales_orders": "sales order header; total_amount is the order value",
    "sales_order_lines": "items on a sales order: ordered/delivered/invoiced quantity, line_amount",
    "sales_billings": "billing documents sent to customers (billed sales)",
    "sales_deliveries": "shipments to customers",
    "sales_customers": "customer master, clients, credit limit",
    "sales_quotes": "quotations offered to customers",
    "sales_returns": "customer returns",
    "fin_customer_invoices": "AR / receivables: customer invoices, open (unpaid) amounts, due dates",
    "fin_vendor_bills": "AP / payables: vendor bills (supplier invoices), open amounts, due dates",
    "fin_customer_receipts": "payments received from customers",
    "fin_vendor_payments": "payments made to vendors",
    "fin_journal_lines": "universal journal: every posted debit/credit; source of P&L, revenue, "
                         "expenses, balances, cash",
    "fin_journal_entries": "journal entry headers (GL postings)",
    "fin_accounts": "chart of accounts (general ledger accounts)",
    "fin_posting_defaults": "maps a purpose to a GL account",
    "inv_items": "product / SKU / material master",
    "inv_stock_quants": "current on-hand stock quantity per item and bin",
    "inv_item_valuations": "inventory value (moving-average items)",
    "inv_cost_layers": "inventory value (FIFO items): remaining_qty * unit_cost",
    "inv_stock_moves": "stock movement ledger: receipts, issues, transfers, adjustments",
    "inv_bins": "storage bins inside warehouses",
    "proc_vendors": "vendor / supplier master",
    "proc_purchase_orders": "purchase order (PO) header",
    "proc_purchase_order_lines": "items on a PO: ordered, received, billed quantity",
    "proc_goods_receipts": "goods received from vendors",
    "proc_requisitions": "purchase requests",
    "proc_invoice_matches": "three-way match of vendor invoice, PO and receipt",
    "mfg_boms": "bill of materials header", "mfg_bom_components": "components of a BOM",
    "mfg_production_orders": "manufacturing / work orders",
    "mfg_work_centers": "machines and work centers with capacity",
    "qm_inspection_lots": "quality inspections of received goods",
    "pm_equipment": "equipment / machines under maintenance",
    "pm_maintenance_orders": "repair and preventive maintenance jobs",
    "hr_employees": "employees / staff / headcount",
    "hr_time_entries": "hours worked per day, project, cost center; is_billable",
    "hr_timesheets": "weekly timesheet header per employee",
    "hr_leave_requests": "vacation / absence requests",
    "hr_payroll_runs": "payroll totals per period (gross, tax, net)",
    "hr_payroll_run_lines": "payroll per employee",
    "ps_projects": "projects with budget", "ps_wbs_elements": "work breakdown of projects",
    "crm_leads": "sales leads / prospects", "crm_opportunities": "sales pipeline / deals",
    "crm_activities": "calls, meetings, tasks on leads and opportunities",
    "core_documents": "registry of every business document",
    "core_doc_links": "predecessor -> successor links between documents",
    "hsp_order_tickets": "restaurant orders / checks", "hsp_menu_sections": "restaurant menu sections",
    "hsp_table_reservations": "restaurant table bookings",
}

# (trigger tables, rule). Only rules for tables in the prompt are shown.
RULES: list[tuple[set[str], str]] = [
    ({"fin_journal_lines"},
     "GL amounts: use functional_debit_amount / functional_credit_amount and is_posted = true. "
     "Join fin_accounts for account_type. Revenue = SUM(credit - debit) on REVENUE accounts; "
     "expense = SUM(debit - credit) on EXPENSE accounts; net income (profit) = "
     "SUM(credit - debit) over REVENUE and EXPENSE lines together, positive = profit; "
     "asset balance = SUM(debit - credit); liability/equity balance = SUM(credit - debit). "
     "Filter dates on fin_journal_lines.posting_date."),
    ({"fin_accounts", "fin_journal_lines"},
     "Cash position = SUM(debit - credit) over accounts with is_cash_equivalent = true."),
    ({"fin_customer_invoices"},
     "Receivables / outstanding / unpaid = SUM(open_amount) where status IN "
     "('POSTED','PARTIALLY_PAID'). Overdue adds due_date < CURRENT_DATE AND open_amount > 0. "
     "Invoiced value = gross_amount, excluding status DRAFT and REVERSED. "
     "Aging buckets by days past due: current (<=0), 1-30, 31-60, 61-90, over 90."),
    ({"fin_vendor_bills"},
     "Payables / owed to vendors = SUM(open_amount) where status IN ('POSTED','PARTIALLY_PAID'). "
     "Overdue adds due_date < CURRENT_DATE AND open_amount > 0. Billed value = gross_amount, "
     "excluding status DRAFT and REVERSED."),
    ({"sales_orders"},
     "'Open' sales orders = status IN ('CONFIRMED','PARTIALLY_DELIVERED'). Unless the user asks "
     "about revenue or accounting, sales by customer/item/month come from sales orders."),
    ({"sales_order_lines"},
     "Per-item sales amounts come from sales_order_lines.line_amount (already net of discount)."),
    ({"proc_purchase_orders"},
     "'Open' purchase orders = status IN ('APPROVED','SENT','PARTIALLY_RECEIVED')."),
    ({"sales_deliveries"},
     "On-time delivery = delivery_date <= sales_orders.requested_date over POSTED deliveries whose "
     "order has a requested_date."),
    ({"inv_stock_quants"},
     "On-hand quantity = SUM(inv_stock_quants.on_hand_qty); warehouse via inv_bins.warehouse_id. "
     "Below reorder point = active items with reorder_point > 0 and on-hand <= reorder_point."),
    ({"inv_item_valuations", "inv_cost_layers"},
     "Total inventory value = SUM(inv_item_valuations.total_value) plus "
     "SUM(inv_cost_layers.remaining_qty * unit_cost); aggregate each separately, never join them."),
    ({"crm_opportunities"},
     "Open pipeline = stage NOT IN ('WON','LOST'). Weighted pipeline = "
     "SUM(estimated_value * probability_percent / 100)."),
    ({"hr_time_entries"},
     "Hours come from hr_time_entries.hours (daily detail). Do not filter on timesheet status "
     "unless approved/submitted hours are requested."),
    ({"hr_employees"}, "Employee name = first_name || ' ' || last_name. Filter on employee status only "
                       "when the user says active or current."),
    ({"core_documents"}, "core_documents.doc_id is the id of the business record."),
]

SYNONYMS = {
    "supplier": "vendor", "client": "customer", "buyer": "customer", "product": "item",
    "sku": "item", "material": "item", "staff": "employee", "worker": "employee",
    "headcount": "employee", "revenue": "journal account", "profit": "journal account",
    "expense": "journal account", "income": "journal account", "cost": "journal account",
    "cash": "journal account", "receivable": "customer invoice", "ar": "customer invoice",
    "payable": "vendor bill", "ap": "vendor bill", "owe": "invoice bill", "owed": "invoice bill",
    "overdue": "invoice bill", "aging": "invoice bill", "stock": "stock quant item",
    "hand": "stock quant", "po": "purchase order", "pos": "purchase order", "deal": "opportunity",
    "pipeline": "opportunity", "bom": "bom component", "vacation": "leave", "absence": "leave",
    "hour": "time entry", "shipment": "delivery", "shipped": "delivery", "salary": "employee",
    "booking": "reservation", "machine": "equipment work center", "inspection": "inspection lot",
    "sale": "sales order", "sold": "sales order line", "value": "valuation",
    "inventory": "item stock quant valuation",
}


def enrich(schema: Schema, *, allow_compensation: bool = False) -> Schema:
    """Return a copy with logical FKs, enums and descriptions; blocked objects removed."""
    names = {t.name for t in schema.tables}
    blocked = set(BLOCKED_COLUMNS)
    if not allow_compensation:
        blocked |= COMPENSATION_COLUMNS
    out: list[Table] = []
    for t in schema.tables:
        if t.schema != "public" or t.name in BLOCKED_TABLES:
            continue
        cols = []
        for c in t.columns:
            if c.name == "tenant_id" or (t.name, c.name) in blocked:
                continue
            values = c.enum_values or ENUMS.get((t.name, c.name))
            cols.append(replace(c, enum_values=values))
        visible = {c.name for c in cols}
        fks = [fk for fk in t.foreign_keys
               if fk.column in visible and fk.referenced_table not in BLOCKED_TABLES]
        have = {fk.column for fk in fks}
        for c in cols:
            target = _BY_TABLE_COLUMN.get((t.name, c.name)) or _BY_COLUMN.get(c.name)
            if target in names and c.name not in have and target not in BLOCKED_TABLES:
                fks.append(ForeignKey(c.name, "public", target, "id"))
        out.append(Table(t.schema, t.name, DESCRIPTIONS.get(t.name) or t.comment, cols, fks))
    return Schema(out)


def rules_for(tables: list[Table]) -> list[str]:
    names = {t.name for t in tables}
    return [text for triggers, text in RULES if triggers <= names]
