"""The balance query engine behind the hledger.balance action.

Expected numbers in fixtures/query_cases.json were printed by real hledger
1.52.4 (tests/capture_query_cases.py); test_against_real_hledger re-checks them
whenever hledger is installed.
"""

import json
import shlex
import shutil
import subprocess
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from custom_components.hledger.ledger import (
    STATUSES,
    Query,
    parse,
    query,
    query_command,
    unknown_accounts,
)

FIXTURES = Path(__file__).parent / "fixtures"
CASES_FILE = FIXTURES / "query_cases.json"
CASES = json.loads(CASES_FILE.read_text()) if CASES_FILE.exists() else []
FORECAST = "--forecast=2026-12-01..2027-01-01"  # hledger-web's flag in the capture


def make_query(d: dict) -> Query:
    """A Query from a case's JSON form."""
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


@pytest.fixture(scope="module")
def journal():
    return parse(json.loads((FIXTURES / "transactions_query_1_52.json").read_text()))


# --- the reported command ---------------------------------------------------------------


def test_command_full():
    q = Query(
        end=date(2026, 11, 29), begin=date(2026, 11, 20), accounts=("expenses",),
        statuses=frozenset({"cleared", "unmarked"}), exclude_tags=("bucket",), depth=2,
    )
    assert query_command(q) == (
        "hledger bal -b 2026-11-20 -e 2026-11-29 -N --depth 2 -C -U "
        "'not:tag:^bucket$' '^expenses(:|$)'"
    )


def test_command_minimal_has_no_status_flags_or_pattern():
    assert query_command(Query(end=date(2026, 11, 29))) == "hledger bal -e 2026-11-29 -N"


def test_command_flag_order():
    q = Query(
        end=date(2026, 12, 1), statuses=frozenset({"pending"}), real_only=True, forecast=True,
        include_tags=("trip", "extra"), exclude_tags=("bucket",), accounts=("expenses:food", "assets"),
    )
    assert query_command(q, auto=True) == (
        "hledger bal -e 2026-12-01 -N -P --real --forecast=PERIOD --auto "
        "'tag:^trip$' 'tag:^extra$' 'not:tag:^bucket$' '^expenses:food(:|$)' '^assets(:|$)'"
    )


def test_command_escapes_regex_characters():
    q = Query(end=date(2026, 11, 29), accounts=("expenses:a.b (x)",), include_tags=("a+b",))
    assert query_command(q) == (
        "hledger bal -e 2026-11-29 -N 'tag:^a\\+b$' '^expenses:a\\.b\\ \\(x\\)(:|$)'"
    )


def test_statuses_constant():
    assert STATUSES == ("cleared", "pending", "unmarked")


# --- answers, against hledger's own -----------------------------------------------------


def test_cases_were_captured():
    assert len(CASES) >= 16


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_case(journal, case):
    got = query(journal, make_query(case["query"]), "$")
    assert got.accounts == {a: Decimal(v) for a, v in case["rows"].items()}
    assert got.total == Decimal(case["total"])
    assert got.cleared + got.pending + got.unmarked == got.total


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_case_command_is_the_captured_one(case):
    """The capture ran exactly the command the action reports."""
    q = make_query(case["query"])
    args = shlex.split(query_command(q))[2:]
    if q.forecast:
        args = [FORECAST if a == "--forecast=PERIOD" else a for a in args]
    assert args == case["command_args"]


def test_status_parts(journal):
    got = query(journal, make_query({"end": "2026-11-29", "accounts": ["expenses:pets"]}), "$")
    # -50 cleared (payday); 20 vet (pending txn) + 7 (own ! posting) pending
    assert (got.cleared, got.pending, got.unmarked) == (Decimal("-50"), Decimal("27"), Decimal("0"))


def test_other_commodities(journal):
    got = query(journal, make_query({"end": "2026-11-29", "accounts": ["expenses:food"]}), "$")
    assert got.other == {"EUR": Decimal("12.50")}
    assert "EUR" not in str(got.accounts)


def test_rows_with_only_other_commodities_are_left_out(journal):
    q = make_query({"end": "2026-11-10", "begin": "2026-11-09", "accounts": ["expenses"]})
    got = query(journal, q, "$")
    assert got.accounts == {}
    assert got.total == 0
    assert got.other == {"EUR": Decimal("12.50")}


def test_unknown_accounts(journal):
    assert unknown_accounts(journal, ["expenses", "EXPENSES:FOOD", "expenses:food:grocery", "nope"]) == ["nope"]
    # hledger compares letter by letter: STRASSE isn't Straße
    assert unknown_accounts(journal, ["EXPENSES:STRASSE", "Expenses:STRAßE"]) == ["EXPENSES:STRASSE"]


# --- the capture is still what hledger prints -------------------------------------------


def _hledger_rows(args: list[str]) -> tuple[dict[str, Decimal], Decimal]:
    out = subprocess.run(
        ["hledger", "-f", str(FIXTURES / "query.journal"), "bal", *args, "-O", "json"],
        check=True, capture_output=True, text=True,
    ).stdout
    rows, total = json.loads(out)

    def dollars(amounts):
        q = Decimal(0)
        for a in amounts:
            if a["acommodity"] == "$":
                m = a["aquantity"]
                q += Decimal(int(m["decimalMantissa"])).scaleb(-int(m["decimalPlaces"]))
        return q

    got = {r[0]: dollars(r[3]) for r in rows}
    return {a: v for a, v in got.items() if v != 0}, dollars(total)


@pytest.mark.skipif(shutil.which("hledger") is None, reason="hledger not installed")
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_against_real_hledger(case):
    rows, total = _hledger_rows(case["command_args"])
    assert rows == {a: Decimal(v) for a, v in case["rows"].items()}
    assert total == Decimal(case["total"])
