"""Journal maths for the hledger integration.

Pure Python with no Home Assistant imports, so it can be tested on its own.
Input is hledger-web's /transactions JSON, already resolved by hledger
(inferred amounts filled in, includes merged, auto/forecast applied when
hledger-web was started with those flags). This module only adds numbers up
and selects transactions; it never interprets journal syntax.
"""

from __future__ import annotations

import logging
import re
import shlex
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .const import ITEM_CEILING

_LOGGER = logging.getLogger(__name__)

ZERO = Decimal(0)
_STATUS = {"Cleared": "cleared", "Pending": "pending", "Unmarked": "unmarked"}
# Posting kind field: "ptype" up to hledger 1.52, "preal" from 1.99.1.
_VIRTUAL = {"RegularPosting": "no", "VirtualPosting": "unbalanced", "BalancedVirtualPosting": "balanced"}
GENERATED_TAG = "_generated-transaction"
# Present when hledger-web runs with --auto and an auto posting rule applied.
AUTO_TAGS = {"_generated-posting", "_modified-transaction"}


@dataclass(frozen=True)
class Posting:
    account: str
    amounts: dict[str, Decimal]
    status: str  # effective: the posting's own status if marked, else the transaction's
    own_status: str
    date: date  # effective: the posting's own date if set, else the transaction's
    date2: date | None
    own_date: date | None
    own_date2: date | None
    comment: str
    tags: dict[str, str]
    virtual: str  # "no" | "unbalanced" | "balanced"


@dataclass(frozen=True)
class Txn:
    date: date
    date2: date | None
    status: str
    code: str
    description: str
    comment: str
    tags: dict[str, str]
    generated: bool
    file: str
    line: int
    postings: tuple[Posting, ...]


@dataclass(frozen=True)
class Journal:
    transactions: tuple[Txn, ...]
    precision: dict[str, int]
    auto: bool = False  # auto postings present (hledger-web started with --auto)


@dataclass(frozen=True)
class Balance:
    state: Decimal
    cleared: Decimal
    uncleared: Decimal
    scheduled: Decimal
    other: dict[str, Decimal]


@dataclass(frozen=True)
class ItemList:
    items: list[dict]
    total: Decimal
    start: date | None
    end: date
    truncated: bool


@dataclass(frozen=True)
class ListFilter:
    expense_prefix: str
    hide_tags: frozenset[str]
    only_accounts: tuple[str, ...]
    name_tag: str = ""  # tag whose value names a transaction with no description
    cost_mode: str = "expenses"  # "expenses" | "outflow"
    cost_account: str = ""  # for "outflow": money leaving this account (and subaccounts)


# --- parsing -----------------------------------------------------------------------


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def _tags(pairs: list) -> dict[str, str]:
    """Name → value, hidden "_" tags omitted; a repeated name keeps its last value."""
    return {name: value for name, value in pairs if not name.startswith("_")}


def _quantity(amount: dict) -> Decimal:
    q = amount["aquantity"]
    return Decimal(int(q["decimalMantissa"])).scaleb(-int(q["decimalPlaces"]))


def parse(raw: list[dict]) -> Journal:
    """Parse hledger-web /transactions JSON. Raises ValueError if it isn't that."""
    if not isinstance(raw, list):
        raise ValueError("unreadable transactions: expected a list")
    precision: dict[str, int] = {}
    txns = []
    auto = False
    try:
        for t in raw:
            tdate = date.fromisoformat(t["tdate"])
            tstatus = _STATUS[t["tstatus"]]
            pos = t["tsourcepos"][0]
            postings = []
            if any(name in AUTO_TAGS for name, _ in t.get("ttags", [])):
                auto = True
            for p in t["tpostings"]:
                if any(name in AUTO_TAGS for name, _ in p.get("ptags", [])):
                    auto = True
                amounts: dict[str, Decimal] = {}
                for a in p["pamount"]:
                    c = a["acommodity"]
                    amounts[c] = amounts.get(c, ZERO) + _quantity(a)
                    prec = (a.get("astyle") or {}).get("asprecision")
                    if isinstance(prec, int):
                        precision[c] = max(precision.get(c, 0), prec)
                own_status = _STATUS[p["pstatus"]]
                own_date = _date(p.get("pdate"))
                own_date2 = _date(p.get("pdate2"))
                kind = p.get("preal", p.get("ptype"))
                postings.append(
                    Posting(
                        account=p["paccount"],
                        amounts=amounts,
                        status=own_status if own_status != "unmarked" else tstatus,
                        own_status=own_status,
                        date=own_date or tdate,
                        date2=own_date2 or _date(t.get("tdate2")),
                        own_date=own_date,
                        own_date2=own_date2,
                        comment=(p.get("pcomment") or "").strip(),
                        tags=_tags(p.get("ptags", [])),
                        virtual=_VIRTUAL.get(kind, "no"),
                    )
                )
            txns.append(
                Txn(
                    date=tdate,
                    date2=_date(t.get("tdate2")),
                    status=tstatus,
                    code=t.get("tcode") or "",
                    description=t.get("tdescription") or "",
                    comment=(t.get("tcomment") or "").strip(),
                    tags=_tags(t.get("ttags", [])),
                    generated=any(name == GENERATED_TAG for name, _ in t.get("ttags", [])),
                    file=pos["sourceName"],
                    line=int(pos["sourceLine"]),
                    postings=tuple(postings),
                )
            )
    except (KeyError, IndexError, TypeError, ValueError) as err:
        raise ValueError(f"unreadable transactions: {err!r}") from err
    return Journal(transactions=tuple(txns), precision=precision, auto=auto)


def account_names(journal: Journal) -> list[str]:
    """Every account used, plus all of their parents, sorted."""
    names: set[str] = set()
    for t in journal.transactions:
        for p in t.postings:
            parts = p.account.split(":")
            names.update(":".join(parts[:i]) for i in range(1, len(parts) + 1))
    return sorted(names)


def commodities_by_use(journal: Journal) -> list[str]:
    """Commodities ordered by how many postings use them, most first."""
    counts = Counter(c for t in journal.transactions for p in t.postings for c in p.amounts)
    return sorted(counts, key=lambda c: (-counts[c], c))


def to_number(q: Decimal, commodity: str, journal: Journal) -> float:
    """A float for HA state/attributes, rounded to the commodity's precision."""
    places = journal.precision.get(commodity)
    if places is not None:
        q = q.quantize(Decimal(1).scaleb(-places))
    return float(q)


# --- balances ---------------------------------------------------------------------------


def account_matches(account: str, selected: str) -> bool:
    return account == selected or account.startswith(selected + ":")


def balances(
    journal: Journal,
    accounts: list[str],
    today: date,
    commodity: str,
    real_only: bool,
) -> dict[str, Balance]:
    """Inclusive balance of each account as of today, in the main commodity.

    real_only leaves out every virtual posting, (…) and […], like hledger's --real.
    """
    sums = {a: {"state": ZERO, "cleared": ZERO, "uncleared": ZERO, "scheduled": ZERO, "other": {}} for a in accounts}
    for t in journal.transactions:
        if t.generated:
            continue
        for p in t.postings:
            if real_only and p.virtual != "no":
                continue
            for selected in accounts:
                if not account_matches(p.account, selected):
                    continue
                s = sums[selected]
                for c, q in p.amounts.items():
                    if c != commodity:
                        if p.date <= today:
                            s["other"][c] = s["other"].get(c, ZERO) + q
                        continue
                    s["scheduled"] += q
                    if p.date <= today:
                        s["state"] += q
                        s["cleared" if p.status == "cleared" else "uncleared"] += q
    return {
        a: Balance(
            state=s["state"],
            cleared=s["cleared"],
            uncleared=s["uncleared"],
            scheduled=s["scheduled"],
            other={c: q for c, q in s["other"].items() if q != 0},
        )
        for a, s in sums.items()
    }


def reproduce_command(account: str, today: date, real_only: bool = False, auto: bool = False) -> str:
    """The hledger command that prints the same balance as the sensor."""
    pattern = "^" + re.escape(account) + "(:|$)"
    tomorrow = (today + timedelta(days=1)).isoformat()
    flags = (" --real" if real_only else "") + (" --auto" if auto else "")
    return f"hledger bal -e {tomorrow} -N --depth {account.count(':') + 1}{flags} {shlex.quote(pattern)}"


# --- item lists ----------------------------------------------------------------------------


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def _cost(t: Txn, flt: ListFilter, commodity: str) -> Decimal:
    """What a transaction is expected to cost, in the main commodity.

    "expenses": the sum of postings under the expense prefix.
    "outflow": money leaving cost_account (and its subaccounts), counting only
    real postings, since virtual ones don't move money. Money coming in counts
    negative.
    """
    if flt.cost_mode == "outflow":
        return -sum(
            (
                p.amounts.get(commodity, ZERO)
                for p in t.postings
                if p.virtual == "no" and account_matches(p.account, flt.cost_account)
            ),
            ZERO,
        )
    return sum(
        (p.amounts.get(commodity, ZERO) for p in t.postings if account_matches(p.account, flt.expense_prefix)),
        ZERO,
    )


def _name(t: Txn, flt: ListFilter) -> str:
    """Description; else the named tag's value; else the first non-asset account; else the first account."""
    if t.description:
        return t.description
    if flt.name_tag and t.tags.get(flt.name_tag):
        return t.tags[flt.name_tag]
    for p in t.postings:
        if not account_matches(p.account, "assets"):
            return p.account
    return t.postings[0].account if t.postings else ""


def _item(t: Txn, today: date, commodity: str, flt: ListFilter, journal: Journal) -> dict:
    description = _name(t, flt)
    payee, sep, note = description.partition("|")
    return {
        "id": f"{t.file}:{t.line}" + (f":{t.date.isoformat()}" if t.generated else ""),
        "date": t.date.isoformat(),
        "date2": _iso(t.date2),
        "days_until": (t.date - today).days,
        "status": t.status,
        "code": t.code,
        "description": description,
        "payee": payee.strip() if sep else description,
        "note": note.strip() if sep else "",
        "comment": t.comment,
        "tags": dict(t.tags),
        "forecast": t.generated,
        "cost": to_number(_cost(t, flt, commodity), commodity, journal),
        "postings": [
            {
                "account": p.account,
                "amount": to_number(p.amounts.get(commodity, ZERO), commodity, journal),
                "commodity": commodity,
                "other_amounts": {
                    c: to_number(q, c, journal) for c, q in p.amounts.items() if c != commodity
                },
                "status": p.own_status,
                "date": _iso(p.own_date),
                "date2": _iso(p.own_date2),
                "comment": p.comment,
                "tags": dict(p.tags),
                "virtual": p.virtual != "no",
            }
            for p in t.postings
        ],
    }


def _keep(t: Txn, flt: ListFilter) -> bool:
    if t.status == "cleared":
        return False
    tags = set(t.tags) | {name for p in t.postings for name in p.tags}
    if tags & flt.hide_tags:
        return False
    if flt.only_accounts and not any(
        account_matches(p.account, a) for p in t.postings for a in flt.only_accounts
    ):
        return False
    return True


def _item_list(
    journal: Journal,
    selected: list[Txn],
    today: date,
    commodity: str,
    flt: ListFilter,
    start: date | None,
    end: date,
    option: str,
) -> ItemList:
    selected.sort(key=lambda t: (t.date, t.file, t.line))
    truncated = len(selected) > ITEM_CEILING
    if truncated:
        _LOGGER.warning(
            "%d transactions matched; only the first %d are listed. Narrow the %s option",
            len(selected), ITEM_CEILING, option,
        )
        selected = selected[:ITEM_CEILING]
    total = sum((_cost(t, flt, commodity) for t in selected), ZERO)
    return ItemList(
        items=[_item(t, today, commodity, flt, journal) for t in selected],
        total=total,
        start=start,
        end=end,
        truncated=truncated,
    )


def upcoming(journal: Journal, today: date, days: int, commodity: str, flt: ListFilter) -> ItemList:
    """Uncleared transactions dated today through today + days (forecasts included)."""
    end = today + timedelta(days=days)
    selected = [t for t in journal.transactions if today <= t.date <= end and _keep(t, flt)]
    return _item_list(journal, selected, today, commodity, flt, today, end, "upcoming window")


def overdue(journal: Journal, today: date, days: int, commodity: str, flt: ListFilter) -> ItemList:
    """Uncleared transactions dated before today, back `days` days (0 = no limit)."""
    start = today - timedelta(days=days) if days else None
    end = today - timedelta(days=1)
    selected = [
        t
        for t in journal.transactions
        if not t.generated and t.date <= end and (start is None or t.date >= start) and _keep(t, flt)
    ]
    return _item_list(journal, selected, today, commodity, flt, start, end, "overdue window")


# --- balance queries (the hledger.balance action) ----------------------------------------

STATUSES = ("cleared", "pending", "unmarked")
_STATUS_FLAG = {"cleared": "-C", "pending": "-P", "unmarked": "-U"}


@dataclass(frozen=True)
class Query:
    """One `hledger balance` slice. Each field stands for one hledger flag or query term."""

    end: date  # exclusive, like -e
    accounts: tuple[str, ...] = ()  # each with its subaccounts; () = every account
    begin: date | None = None  # inclusive, like -b
    statuses: frozenset[str] = frozenset(STATUSES)
    include_tags: tuple[str, ...] = ()  # posting must have every one
    exclude_tags: tuple[str, ...] = ()  # posting must have none
    depth: int | None = None
    real_only: bool = False
    forecast: bool = False


@dataclass(frozen=True)
class QueryResult:
    total: Decimal
    cleared: Decimal
    pending: Decimal
    unmarked: Decimal
    accounts: dict[str, Decimal]  # rows, sorted by name, zero rows left out
    other: dict[str, Decimal]  # other commodities, zero left out


def _folded_match(account: str, selected: list[str]) -> bool:
    a = account.lower()
    return any(a == s or a.startswith(s + ":") for s in selected)


def query(journal: Journal, q: Query, commodity: str) -> QueryResult:
    """What `query_command(q)` prints for the main commodity, computed from the journal.

    hledger's rules: a posting's own date and status win over its transaction's; a
    posting has its transaction's tags too; account and tag names ignore case
    letter by letter (str.lower, not casefold: hledger doesn't match "ss" to "ß").
    """
    selected = [a.lower() for a in q.accounts]
    include = {t.lower() for t in q.include_tags}
    exclude = {t.lower() for t in q.exclude_tags}
    statuses = q.statuses or frozenset(STATUSES)
    parts = dict.fromkeys(STATUSES, ZERO)
    rows: dict[str, Decimal] = {}
    other: dict[str, Decimal] = {}
    for t in journal.transactions:
        if t.generated and not q.forecast:
            continue
        txn_tags = {name.lower() for name in t.tags}
        for p in t.postings:
            if p.date >= q.end or (q.begin is not None and p.date < q.begin):
                continue
            if p.status not in statuses or (q.real_only and p.virtual != "no"):
                continue
            if selected and not _folded_match(p.account, selected):
                continue
            tags = txn_tags | {name.lower() for name in p.tags}
            if not include <= tags or exclude & tags:
                continue
            row = ":".join(p.account.split(":")[: q.depth]) if q.depth else p.account
            for c, amount in p.amounts.items():
                if c == commodity:
                    rows[row] = rows.get(row, ZERO) + amount
                    parts[p.status] += amount
                else:
                    other[c] = other.get(c, ZERO) + amount
    return QueryResult(
        total=sum(parts.values(), ZERO),
        cleared=parts["cleared"],
        pending=parts["pending"],
        unmarked=parts["unmarked"],
        accounts={a: v for a, v in sorted(rows.items()) if v != 0},
        other={c: v for c, v in sorted(other.items()) if v != 0},
    )


def query_command(q: Query, auto: bool = False) -> str:
    """The hledger command that prints the same rows and total as `query(q)`."""
    args = ["hledger", "bal"]
    if q.begin is not None:
        args += ["-b", q.begin.isoformat()]
    args += ["-e", q.end.isoformat(), "-N"]
    if q.depth:
        args += ["--depth", str(q.depth)]
    statuses = q.statuses or frozenset(STATUSES)
    if statuses != frozenset(STATUSES):
        args += [_STATUS_FLAG[s] for s in STATUSES if s in statuses]
    if q.real_only:
        args.append("--real")
    if q.forecast:
        # hledger-web's own forecast period isn't visible here; the user fills it in.
        args.append("--forecast=PERIOD")
    if auto:
        args.append("--auto")
    args += [f"tag:^{re.escape(t)}$" for t in q.include_tags]
    args += [f"not:tag:^{re.escape(t)}$" for t in q.exclude_tags]
    args += ["^" + re.escape(a) + "(:|$)" for a in q.accounts]
    return " ".join(args[:2] + [shlex.quote(a) for a in args[2:]])


def unknown_accounts(journal: Journal, accounts: Iterable[str]) -> list[str]:
    """The given accounts that aren't in the journal (parents count), ignoring case."""
    known = {a.lower() for a in account_names(journal)}
    return [a for a in accounts if a.lower() not in known]
