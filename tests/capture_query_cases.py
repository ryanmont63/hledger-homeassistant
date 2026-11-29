"""Record what real hledger prints for tests/fixtures/query.journal.

Run after changing query.journal or CASES (needs hledger and hledger-web 1.52):

    .venv/bin/python tests/capture_query_cases.py

Writes fixtures/transactions_query_1_52.json (hledger-web's /transactions) and
fixtures/query_cases.json (each case's Query, the exact hledger arguments, and
the `$` rows and total hledger printed for them).
"""

import json
import shlex
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.hledger.ledger import Query, query_command  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
JOURNAL = FIXTURES / "query.journal"
FORECAST = "--forecast=2026-12-01..2027-01-01"
NOV29 = "2026-11-29"

# name -> Query fields as JSON (see tests/test_query.py make_query)
CASES = {
    "all_expenses": {"end": NOV29, "accounts": ["expenses"]},
    "cleared_only": {"end": NOV29, "accounts": ["expenses"], "statuses": ["cleared"]},
    "pending_only": {"end": NOV29, "accounts": ["expenses"], "statuses": ["pending"]},
    "unmarked_only": {"end": NOV29, "accounts": ["expenses"], "statuses": ["unmarked"]},
    "cleared_and_unmarked": {"end": NOV29, "accounts": ["expenses"], "statuses": ["cleared", "unmarked"]},
    "begin_only": {"end": NOV29, "begin": "2026-11-07", "accounts": ["expenses"]},
    "begin_and_end": {"end": "2026-11-09", "begin": "2026-11-05", "accounts": ["expenses"]},
    "posting_date_past_end": {"end": "2026-11-19", "accounts": ["expenses:pets"]},
    "posting_date_after_begin": {"end": NOV29, "begin": "2026-11-15", "accounts": ["expenses:pets"]},
    "include_one_tag": {"end": NOV29, "accounts": ["expenses"], "include_tags": ["trip"]},
    "include_two_tags": {"end": NOV29, "accounts": ["expenses"], "include_tags": ["trip", "extra"]},
    "exclude_transaction_tag": {"end": NOV29, "accounts": ["expenses"], "exclude_tags": ["bucket"]},
    "exclude_buckets_not_bucket": {"end": NOV29, "accounts": ["expenses"], "exclude_tags": ["buckets"]},
    "exclude_two_tags": {"end": NOV29, "accounts": ["expenses"], "exclude_tags": ["bucket", "trip"]},
    "tag_case": {"end": NOV29, "accounts": ["expenses"], "include_tags": ["BUCKET"]},
    "account_case": {"end": NOV29, "accounts": ["EXPENSES:FOOD"]},
    "sharp_s_upper": {"end": NOV29, "accounts": ["EXPENSES:STRASSE"]},
    "sharp_s_exact_case_folded": {"end": NOV29, "accounts": ["expenses:straße"]},
    "overlapping_accounts": {"end": NOV29, "accounts": ["expenses", "expenses:food"]},
    "two_accounts": {"end": NOV29, "accounts": ["expenses:pets", "assets:check"]},
    "depth_1": {"end": NOV29, "accounts": ["expenses"], "depth": 1},
    "depth_2": {"end": NOV29, "accounts": ["expenses"], "depth": 2},
    "real_only": {"end": NOV29, "accounts": ["expenses"], "real_only": True},
    "forecast_december": {"end": "2027-01-01", "begin": "2026-12-01", "accounts": ["expenses"], "forecast": True},
    "no_forecast_december": {"end": "2027-01-01", "begin": "2026-12-01", "accounts": ["expenses"]},
    "whole_journal_far_future": {"end": "2051-01-01"},
    "bridge_spent": {
        "end": NOV29, "begin": "2026-11-20", "accounts": ["expenses"],
        "statuses": ["cleared", "unmarked"], "exclude_tags": ["bucket"], "depth": 2,
    },
}


def _query(d: dict) -> Query:
    kw = dict(d)
    kw["end"] = date.fromisoformat(kw["end"])
    if kw.get("begin"):
        kw["begin"] = date.fromisoformat(kw["begin"])
    for key in ("accounts", "include_tags", "exclude_tags"):
        if key in kw:
            kw[key] = tuple(kw[key])
    if "statuses" in kw:
        kw["statuses"] = frozenset(kw["statuses"])
    return Query(**kw)


def _dollars(amounts: list[dict]) -> Decimal:
    q = Decimal(0)
    for a in amounts:
        if a["acommodity"] == "$":
            m = a["aquantity"]
            q += Decimal(int(m["decimalMantissa"])).scaleb(-int(m["decimalPlaces"]))
    return q


def capture_transactions() -> None:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        ["hledger-web", "-f", str(JOURNAL), "--serve-api", "--host", "127.0.0.1",
         "--port", str(port), "--allow=view", FORECAST],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(100):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/transactions") as r:
                    body = json.load(r)
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise SystemExit("hledger-web did not start")
    finally:
        proc.terminate()
        proc.wait()
    # Keep this machine's paths out of the fixture, as the other fixtures do.
    text = json.dumps(body, indent=1).replace(str(FIXTURES) + "/", "/journals/")
    (FIXTURES / "transactions_query_1_52.json").write_text(text + "\n")


def capture_cases() -> None:
    out = []
    for name, fields in CASES.items():
        q = _query(fields)
        args = shlex.split(query_command(q))[2:]
        if q.forecast:
            args = [FORECAST if a == "--forecast=PERIOD" else a for a in args]
        printed = subprocess.run(
            ["hledger", "-f", str(JOURNAL), "bal", *args, "-O", "json"],
            check=True, capture_output=True, text=True,
        ).stdout
        rows, total = json.loads(printed)
        dollars = {r[0]: _dollars(r[3]) for r in rows}
        out.append({
            "name": name,
            "query": fields,
            "command_args": args,
            "rows": {a: str(v) for a, v in dollars.items() if v != 0},
            "total": str(_dollars(total)),
        })
    (FIXTURES / "query_cases.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    capture_transactions()
    capture_cases()
    print(f"captured {len(CASES)} cases")
