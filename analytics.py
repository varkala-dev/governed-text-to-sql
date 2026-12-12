"""Offline, caller-scoped synthetic finance analytics; no arbitrary SQL input."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import date
from enum import Enum
import json
from pathlib import Path
import re
import sqlite3


ROOT = Path(__file__).resolve().parent
TENANTS = ("north", "south")
DATA_VERSION = "fictional-payments-v1"
CATALOG_VERSION = "finance-metrics-v1"
MAX_QUESTION = 400


class Metric(str, Enum):
    SETTLED_COUNT = "settled_payment_count"
    SETTLED_VOLUME = "settled_volume"
    CHANNEL_VOLUME = "settled_volume_by_channel"
    REFUND_TOTAL = "completed_refund_total"


CATALOG = {
    Metric.SETTLED_COUNT: "Count settled payment events, not attempts or distinct customers.",
    Metric.SETTLED_VOLUME: "Sum original settled payment amounts without netting refunds. USD cents.",
    Metric.CHANNEL_VOLUME: "Sum original settled amounts by transaction channel. USD cents.",
    Metric.REFUND_TOTAL: "Sum completed refund amounts by the date of the refund. USD cents.",
}
EXAMPLES = [
    "How many settled payments in 2025-02?",
    "What was settled volume for 2025-02?",
    "Show settled volume by channel during 2025-02",
    "How much was refunded in 2025-02?",
]
MONTH = r"[0-9]{4}-[0-9]{2}"
PATTERNS = (
    (Metric.SETTLED_COUNT, r"(?:how many settled payments|count settled payments|show settled payment count|settled payment count)"),
    (Metric.SETTLED_VOLUME, r"(?:what was (?:the )?settled volume|settled volume|show settled volume|total settled payment volume)"),
    (Metric.CHANNEL_VOLUME, r"(?:settled volume by channel|show settled volume by channel|break down settled volume by channel)"),
    (Metric.REFUND_TOTAL, r"(?:how much was refunded|completed refund total|show completed refund total|sum completed refunds)"),
)


@dataclass(frozen=True)
class CallerContext:
    """Demo stand-in for a tenant identity supplied by an authenticated service."""
    tenant: str

    def __post_init__(self):
        if self.tenant not in TENANTS:
            raise ValueError("Unrecognized synthetic tenant context.")


@dataclass(frozen=True)
class Intent:
    metric: Metric
    month: str

    def __post_init__(self):
        if not isinstance(self.metric, Metric):
            raise ValueError("Metric must be an approved catalog enum.")
        month_bounds(self.month)


def month_bounds(month: str) -> tuple[str, str]:
    if not isinstance(month, str) or not re.fullmatch(MONTH, month):
        raise ValueError("Use an explicit calendar month such as 2025-02.")
    year, m = map(int, month.split("-"))
    if not 2000 <= year <= 2099:
        raise ValueError("The demo supports calendar years 2000 through 2099.")
    start = date(year, m, 1)
    stop = date(year + (m == 12), 1 if m == 12 else m + 1, 1)
    return start.isoformat(), stop.isoformat()


def parse_intent(question: str) -> Intent:
    if not isinstance(question, str) or len(question) > MAX_QUESTION or not question.strip():
        raise ValueError("Provide one short question for a supported metric.")
    normalized = " ".join(question.casefold().split()).rstrip("?.").rstrip()
    months = re.findall(rf"\b{MONTH}\b", normalized)
    if len(months) != 1:
        raise ValueError("Specify one calendar month as YYYY-MM. Relative or multiple months are unsupported.")
    try:
        month_bounds(months[0])
    except ValueError:
        raise ValueError("Use a valid calendar month from 2000 through 2099.") from None
    for metric, phrase in PATTERNS:
        match = re.fullmatch(rf"(?:please )?{phrase}(?: in| for| during)? (?P<month>{MONTH})", normalized)
        if match:
            return Intent(metric, match["month"])
    raise ValueError("No approved wording matched the full question. No query ran.")


def baseline_route(question: str) -> str | None:
    """A routing-only comparator, never connected to query execution."""
    if not re.search(MONTH, question):
        return None
    text = question.casefold()
    for phrase, metric in (
        ("settled payments", Metric.SETTLED_COUNT),
        ("settled volume", Metric.SETTLED_VOLUME),
        ("completed refund total", Metric.REFUND_TOTAL),
    ):
        if phrase in text:
            return metric.value
    return None


SCHEMA = """
CREATE TABLE payment_events (
    tenant_key TEXT NOT NULL,
    event_day TEXT NOT NULL,
    event_kind TEXT NOT NULL,
    event_state TEXT NOT NULL,
    channel TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0)
)
"""
WHERE = "tenant_key = ? AND event_day >= ? AND event_day < ? AND event_kind = ? AND event_state = ?"
PLANS = {
    Metric.SETTLED_COUNT: (f"SELECT COUNT(*) AS settled_payment_count FROM payment_events WHERE {WHERE}", "payment", "settled"),
    Metric.SETTLED_VOLUME: (f"SELECT COUNT(*) AS matching_events, SUM(amount_cents) AS amount_cents FROM payment_events WHERE {WHERE}", "payment", "settled"),
    Metric.CHANNEL_VOLUME: (f"SELECT channel, COUNT(*) AS matching_events, SUM(amount_cents) AS amount_cents FROM payment_events WHERE {WHERE} GROUP BY channel ORDER BY channel", "payment", "settled"),
    Metric.REFUND_TOTAL: (f"SELECT COUNT(*) AS matching_events, SUM(amount_cents) AS amount_cents FROM payment_events WHERE {WHERE}", "refund", "completed"),
}
READ_COLUMNS = {"tenant_key", "event_day", "event_kind", "event_state", "channel", "amount_cents", ""}
READ_FUNCTIONS = {"count", "sum"}


def authorizer(action, field, argument, db_name, caller):
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and db_name == "main" and field == "payment_events" and argument in READ_COLUMNS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and argument and argument.casefold() in READ_FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def fixture_rows():
    return json.loads((ROOT / "payment_events.json").read_text(encoding="utf-8"))


def scoped_connection(context: CallerContext) -> sqlite3.Connection:
    """Materialize only caller-scoped rows; even a missing predicate cannot leak others."""
    if not isinstance(context, CallerContext):
        raise TypeError("An explicit backend caller context is required.")
    db = sqlite3.connect(":memory:")
    try:
        db.execute(SCHEMA)
        db.executemany("INSERT INTO payment_events VALUES (?, ?, ?, ?, ?, ?)",
                       (row for row in fixture_rows() if row[0] == context.tenant))
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.set_authorizer(authorizer)
        return db
    except Exception:
        db.close()
        raise


def query(intent: Intent, context: CallerContext) -> dict:
    if not isinstance(context, CallerContext) or not isinstance(intent, Intent):
        raise TypeError("An explicit backend caller context and verified typed intent are required.")
    start, stop = month_bounds(intent.month)
    sql, kind, state = PLANS[intent.metric]
    params = (context.tenant, start, stop, kind, state)
    db = scoped_connection(context)
    try:
        rows = [dict(record) for record in db.execute(sql, params)]
    finally:
        db.close()
    return {
        "status": "answered", "intent": {"metric": intent.metric.value, "month": intent.month},
        "rows": rows, "definition": CATALOG[intent.metric],
        "provenance": {
            "catalog_version": CATALOG_VERSION, "dataset_version": DATA_VERSION, "scope": context.tenant,
            "interval_start_inclusive": start, "interval_end_exclusive": stop, "currency_for_amount_fields": "USD cents",
            "sql_template": sql,
            "bound_parameter_names": ["tenant_key", "from_date", "to_date", "event_kind", "event_state"],
            "bound_parameters": list(params),
        },
        "trace": ["Validated a typed catalog intent.", "Loaded only caller-scoped synthetic rows.",
                  "Ran a fixed parameterized query on a query-only connection."],
    }


def answer(question: str, context: CallerContext) -> dict:
    if not isinstance(context, CallerContext):
        raise TypeError("An explicit backend caller context is required.")
    try:
        intent = parse_intent(question)
    except ValueError as error:
        return {"status": "abstained", "reason": str(error), "rows": [], "provenance": None,
                "trace": ["Intent not approved by wording and calendar rules; no query ran."]}
    return query(intent, context)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    asks = sub.add_parser("ask", help="answer one supported question against synthetic rows")
    asks.add_argument("--tenant", required=True, choices=TENANTS, help="simulate trusted server context")
    asks.add_argument("question")
    sub.add_parser("catalog", help="list approved metrics and exact question examples")
    ev = sub.add_parser("eval", help="run synthetic fixture and abstention comparisons")
    ev.add_argument("--json", type=Path)
    demo = sub.add_parser("export-demo", help="regenerate the standalone replay")
    demo.add_argument("--out", type=Path, default=ROOT / "index.html")
    args = parser.parse_args()
    if args.command == "ask":
        print(json.dumps(answer(args.question, CallerContext(args.tenant)), indent=2))
    elif args.command == "catalog":
        print(json.dumps({"version": CATALOG_VERSION, "metrics": CATALOG, "examples": EXAMPLES}, indent=2))
    else:
        from benchmark import evaluate, render_demo
        if args.command == "export-demo":
            args.out.write_text(render_demo(), encoding="utf-8")
            print(f"Wrote {args.out}")
        else:
            result = evaluate()
            if args.json:
                args.json.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            for name, metric in result["summary"].items():
                print(f"{name}: {metric['matched']}/{metric['total']}")


if __name__ == "__main__":
    main()
