"""Tests for the pure-Python journal maths (no Home Assistant involved)."""

import copy
import logging
import re
import shlex
from datetime import date
from decimal import Decimal

import pytest

from custom_components.hledger import ledger
from custom_components.hledger.ledger import Balance, ListFilter

from .conftest import load_raw

TODAY = date(2026, 11, 28)
NO_FILTER = ListFilter(expense_prefix="expenses", hide_tags=frozenset(), only_accounts=())
VERSIONS = ["transactions_1_52.json", "transactions_1_99_synth.json"]


@pytest.fixture(params=VERSIONS)
def journal(request):
    """The fixture journal as parsed from each hledger JSON variant."""
    return ledger.parse(load_raw(request.param))


@pytest.fixture
def j152(raw_transactions):
    return ledger.parse(raw_transactions)


def by_desc(journal, desc):
    return next(t for t in journal.transactions if t.description == desc)


D = Decimal


# --- parsing -----------------------------------------------------------------------


def test_parse_basic(journal):
    assert len(journal.transactions) == 14
    grocer = by_desc(journal, "Grocer")
    assert grocer.date2 == date(2026, 11, 7)
    card = by_desc(journal, "Card payment")
    checking = next(p for p in card.postings if p.account == "assets:checking")
    assert checking.own_date == date(2026, 11, 22)
    assert checking.date == date(2026, 11, 22)
    assert next(p for p in card.postings if p.account == "budget:tracking").virtual == "unbalanced"
    internet = by_desc(journal, "Internet")
    assert next(p for p in internet.postings if p.account == "assets:reserved").virtual == "balanced"
    assert next(p for p in internet.postings if p.account == "expenses:utilities:internet").virtual == "no"
    forecast = next(t for t in journal.transactions if t.generated)
    assert forecast.description == ""
    assert forecast.date == date(2026, 12, 1)
    landlord = by_desc(journal, "Landlord | November rent")
    assert landlord.tags == {"bill": "rent", "Recurring": "rent"}
    assert landlord.code == "1001"
    assert landlord.status == "cleared"
    assert (landlord.file, landlord.line) == ("/journals/main.journal", 14)
    assert journal.precision == {"$": 2, "EUR": 2}


def test_parse_effective_posting_status(j152):
    split = by_desc(j152, "Split status")
    statuses = {p.account: (p.own_status, p.status) for p in split.postings}
    assert statuses == {
        "expenses:household": ("unmarked", "unmarked"),
        "assets:checking": ("cleared", "cleared"),
    }
    phone = by_desc(j152, "Phone Co")
    assert {p.status for p in phone.postings} == {"pending"}


def test_parse_hidden_tags_omitted(j152):
    forecast = next(t for t in j152.transactions if t.generated)
    assert forecast.tags == {}


def test_parse_rejects_garbage():
    with pytest.raises(ValueError):
        ledger.parse([{"x": 1}])
    with pytest.raises(ValueError):
        ledger.parse({"not": "a list"})
    assert ledger.parse([]).transactions == ()


def test_account_names(j152):
    names = ledger.account_names(j152)
    for n in ["expenses", "expenses:food", "expenses:food:groceries", "expenses:foodtruck", "budget", "budget:tracking"]:
        assert n in names
    assert names == sorted(names)
    assert len(names) == len(set(names))


def test_commodities_by_use(j152):
    assert ledger.commodities_by_use(j152) == ["$", "EUR"]


# --- balances ------------------------------------------------------------------------


def test_balances(journal):
    got = ledger.balances(
        journal, ["assets:checking", "expenses:food", "expenses", "budget:tracking", "assets:euro"], TODAY, "$", False
    )
    assert got["assets:checking"] == Balance(D("1412.80"), D("1469.80"), D("-57.00"), D("302.80"), {})
    assert got["expenses:food"] == Balance(D("85.20"), D("85.20"), D("0"), D("1085.20"), {"EUR": D("12.50")})
    assert got["expenses"] == Balance(D("1447.20"), D("1300.20"), D("147.00"), D("2573.19"), {"EUR": D("12.50")})
    assert got["budget:tracking"].state == D("-1.00")
    assert got["assets:euro"].state == 0
    assert got["assets:euro"].other == {"EUR": D("87.50")}


def test_balances_real_only_matches_hledger_real(j152):
    """real_only leaves out all virtual postings, like `hledger bal --real` ($1,352.80 for checking)."""
    got = ledger.balances(j152, ["budget:tracking", "assets:checking", "assets:reserved"], TODAY, "$", True)
    assert got["budget:tracking"].state == 0
    assert got["assets:reserved"].state == 0
    assert got["assets:checking"].state == D("1352.80")


def test_reproduce_command_real():
    assert (
        ledger.reproduce_command("assets:checking", TODAY, real_only=True)
        == "hledger bal -e 2026-11-29 -N --depth 2 --real '^assets:checking(:|$)'"
    )


def test_balance_main_commodity_absent(j152):
    got = ledger.balances(j152, ["assets:euro", "nope:never"], TODAY, "$", False)
    assert got["assets:euro"] == Balance(D(0), D(0), D(0), D(0), {"EUR": D("87.50")})
    assert got["nope:never"] == Balance(D(0), D(0), D(0), D(0), {})


def test_account_matches():
    assert ledger.account_matches("expenses:food", "expenses:food")
    assert ledger.account_matches("expenses:food:groceries", "expenses:food")
    assert not ledger.account_matches("expenses:foodtruck", "expenses:food")
    assert not ledger.account_matches("expenses", "expenses:food")


def test_reproduce_command():
    assert (
        ledger.reproduce_command("expenses:food", TODAY)
        == "hledger bal -e 2026-11-29 -N --depth 2 '^expenses:food(:|$)'"
    )


def test_reproduce_command_quoting():
    account = "expenses:kid's toys"
    args = shlex.split(ledger.reproduce_command(account, TODAY))
    assert args[-1] == "^" + re.escape(account) + "(:|$)"
    assert args[:6] == ["hledger", "bal", "-e", "2026-11-29", "-N", "--depth"]
    assert args[6] == "2"


# --- item lists ------------------------------------------------------------------------


def test_upcoming(journal):
    got = ledger.upcoming(journal, TODAY, 7, "$", NO_FILTER)
    assert [i["id"] for i in got.items] == [
        "/journals/main.journal:44",
        "/journals/bills.journal:1",
        "/journals/bills.journal:9:2026-12-01",
    ]
    assert got.total == D("1275.99")
    assert (got.start, got.end, got.truncated) == (TODAY, date(2026, 12, 5), False)
    internet, streaming, forecast = got.items
    assert (internet["status"], internet["days_until"], internet["cost"]) == ("pending", 0, 60.0)
    assert (streaming["status"], streaming["cost"], streaming["forecast"]) == ("unmarked", 15.99, False)
    assert forecast["forecast"] is True
    assert forecast["description"] == forecast["payee"] == "expenses:rent"
    assert forecast["cost"] == 1200.0
    assert len(ledger.upcoming(journal, TODAY, 30, "$", NO_FILTER).items) == 4
    today_only = ledger.upcoming(journal, TODAY, 0, "$", NO_FILTER)
    assert [i["description"] for i in today_only.items] == ["Internet"]
    assert today_only.end == TODAY


def test_overdue(journal):
    got = ledger.overdue(journal, TODAY, 30, "$", NO_FILTER)
    assert [i["description"] for i in got.items] == ["Phone Co", "Cafe Paris", "Split status"]
    phone, cafe, split = got.items
    assert phone["days_until"] == -18
    assert cafe["cost"] == 0.0
    assert split["cost"] == 30.0
    assert got.total == D("75.00")
    assert (got.start, got.end) == (date(2026, 10, 29), date(2026, 11, 27))
    unlimited = ledger.overdue(journal, TODAY, 0, "$", NO_FILTER)
    assert [i["description"] for i in unlimited.items][0] == "Old forgotten"
    assert len(unlimited.items) == 4
    assert unlimited.total == D("87.00")
    assert unlimited.start is None


def test_item_schema(raw_transactions):
    raw = copy.deepcopy(next(t for t in raw_transactions if t["tdescription"].startswith("Landlord")))
    raw["tstatus"] = "Unmarked"
    raw["tdate"] = "2026-11-28"
    j = ledger.parse([raw])
    item = ledger.upcoming(j, TODAY, 7, "$", NO_FILTER).items[0]
    assert set(item) == {
        "id", "date", "date2", "days_until", "status", "code", "description", "payee", "note",
        "comment", "tags", "forecast", "cost", "postings",
    }
    assert item["id"] == "/journals/main.journal:14"
    assert item["date"] == "2026-11-28"
    assert item["date2"] is None
    assert item["payee"] == "Landlord"
    assert item["note"] == "November rent"
    assert item["description"] == "Landlord | November rent"
    assert item["comment"] == "bill:rent, Recurring:rent"
    assert item["code"] == "1001"
    assert item["tags"] == {"bill": "rent", "Recurring": "rent"}
    assert item["postings"][0] == {
        "account": "expenses:rent",
        "amount": 1200.0,
        "commodity": "$",
        "other_amounts": {},
        "status": "unmarked",
        "date": None,
        "date2": None,
        "comment": "",
        "tags": {},
        "virtual": False,
    }


def test_item_posting_details(j152):
    got = ledger.overdue(j152, date(2026, 11, 30), 30, "$", NO_FILTER)
    split = next(i for i in got.items if i["description"] == "Split status")
    assert [p["status"] for p in split["postings"]] == ["unmarked", "cleared"]
    cafe = next(i for i in got.items if i["description"] == "Cafe Paris")
    assert cafe["postings"][0]["amount"] == 0.0
    assert cafe["postings"][0]["other_amounts"] == {"EUR": 12.5}


def test_item_posting_date_comment_tags(raw_transactions):
    raw = copy.deepcopy(next(t for t in raw_transactions if t["tdescription"] == "Card payment"))
    raw["tstatus"] = "Pending"
    raw["tdate"] = "2026-11-28"
    raw2 = copy.deepcopy(next(t for t in raw_transactions if t["tdescription"] == "Grocer"))
    raw2["tstatus"] = "Unmarked"
    raw2["tdate"] = "2026-11-28"
    j = ledger.parse([raw, raw2])
    items = {i["description"]: i for i in ledger.upcoming(j, TODAY, 7, "$", NO_FILTER).items}
    checking = next(p for p in items["Card payment"]["postings"] if p["account"] == "assets:checking")
    assert checking["date"] == "2026-11-22"
    assert checking["comment"] == "date:2026-11-22"
    budget = next(p for p in items["Card payment"]["postings"] if p["account"] == "budget:tracking")
    assert budget["virtual"] is True
    groceries = next(p for p in items["Grocer"]["postings"] if p["account"] == "expenses:food:groceries")
    assert groceries["tags"] == {"receipt": "yes"}
    assert items["Grocer"]["date2"] == "2026-11-07"
    assert items["Grocer"]["cost"] == 85.2


def test_filter_hide_tags_and_accounts(j152):
    hide_bills = ListFilter("expenses", frozenset({"bill"}), ())
    assert [i["forecast"] for i in ledger.upcoming(j152, TODAY, 7, "$", hide_bills).items] == [True]
    only_cc = ListFilter("expenses", frozenset(), ("liabilities",))
    assert [i["description"] for i in ledger.upcoming(j152, TODAY, 7, "$", only_cc).items] == ["Streaming"]


def test_expense_prefix_option(j152):
    flt = ListFilter("expenses:utilities", frozenset(), ())
    got = ledger.upcoming(j152, TODAY, 7, "$", flt)
    assert [i["cost"] for i in got.items] == [60.0, 0.0, 0.0]
    assert got.total == D("60.00")


def test_ceiling(raw_transactions, caplog):
    template = next(t for t in raw_transactions if t["tdescription"] == "Streaming")
    raws = []
    for i in range(1005):
        t = copy.deepcopy(template)
        t["tdate"] = "2026-11-28"
        t["tsourcepos"][0]["sourceLine"] = i + 1
        raws.append(t)
    j = ledger.parse(raws)
    with caplog.at_level(logging.WARNING):
        got = ledger.upcoming(j, TODAY, 7, "$", NO_FILTER)
    assert len(got.items) == 1000
    assert got.truncated is True
    assert got.total == D("15990.00")
    assert "upcoming" in caplog.text.lower()


def test_to_number(j152):
    assert ledger.to_number(D("1275.990"), "$", j152) == 1275.99
    assert ledger.to_number(D("1.005"), "XYZ", j152) == 1.005


def test_parse_detects_auto_postings():
    """hledger-web --auto marks generated postings; the journal records that."""
    assert ledger.parse(load_raw("transactions_auto_1_52.json")).auto is True
    assert ledger.parse(load_raw("transactions_1_52.json")).auto is False


def test_balance_includes_auto_postings_like_hledger_auto():
    j = ledger.parse(load_raw("transactions_auto_1_52.json"))
    assert ledger.balances(j, ["budget:food"], TODAY, "$", False)["budget:food"].state == D("-5.00")


def test_reproduce_command_auto():
    assert (
        ledger.reproduce_command("budget:food", TODAY, auto=True)
        == "hledger bal -e 2026-11-29 -N --depth 2 --auto '^budget:food(:|$)'"
    )
    assert ledger.reproduce_command("assets:checking", TODAY, real_only=True, auto=True).endswith(
        "--depth 2 --real --auto '^assets:checking(:|$)'"
    )


# --- item name fallback and cost modes (from real-journal testing) -----------------


def _blank_desc(raw_transactions, desc, tags=None):
    raw = copy.deepcopy(next(t for t in raw_transactions if t["tdescription"] == desc))
    raw["tdescription"] = ""
    raw["tstatus"] = "Pending"
    raw["tdate"] = "2026-11-28"
    if tags is not None:
        raw["ttags"] = tags
    return ledger.parse([raw])


def test_name_falls_back_to_named_tag(raw_transactions):
    j = _blank_desc(raw_transactions, "Streaming", tags=[["Recurring", "Netflix"]])
    flt = ListFilter("expenses", frozenset(), (), name_tag="Recurring")
    item = ledger.upcoming(j, TODAY, 7, "$", flt).items[0]
    assert (item["description"], item["payee"], item["note"]) == ("Netflix", "Netflix", "")


def test_name_tag_missing_falls_back_to_first_non_asset_account(raw_transactions):
    # Opening balances: assets:checking, assets:euro, equity:opening
    j = _blank_desc(raw_transactions, "Opening balances", tags=[])
    flt = ListFilter("expenses", frozenset(), (), name_tag="Recurring")
    assert ledger.upcoming(j, TODAY, 7, "$", flt).items[0]["description"] == "equity:opening"


def test_name_all_asset_postings_uses_first_account(raw_transactions):
    raw = copy.deepcopy(next(t for t in raw_transactions if t["tdescription"] == "Cafe Paris"))
    raw["tdescription"] = ""
    raw["tdate"] = "2026-11-28"
    raw["tpostings"][0]["paccount"] = "assets:cash"  # now assets:cash + assets:euro
    j = ledger.parse([raw])
    assert ledger.upcoming(j, TODAY, 7, "$", NO_FILTER).items[0]["description"] == "assets:cash"


def test_cost_outflow_from_account(j152):
    flt = ListFilter("expenses", frozenset(), (), cost_mode="outflow", cost_account="assets:checking")
    got = ledger.upcoming(j152, TODAY, 7, "$", flt)
    # Internet: real checking posting -60 (the balanced virtual +60 doesn't move money);
    # Streaming is paid from liabilities:cc, so nothing leaves checking; forecast rent -1200.
    assert [i["cost"] for i in got.items] == [60.0, 0.0, 1200.0]
    assert got.total == D("1260.00")


def test_cost_outflow_includes_subaccounts(j152):
    flt = ListFilter("expenses", frozenset(), (), cost_mode="outflow", cost_account="assets")
    got = ledger.overdue(j152, TODAY, 0, "$", flt)
    costs = {i["description"]: i["cost"] for i in got.items}
    assert costs == {"Old forgotten": 12.0, "Phone Co": 45.0, "Cafe Paris": 0.0, "Split status": 30.0}
