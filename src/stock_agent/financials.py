"""Turns the SEC's raw company facts into a small table of figures.

The arithmetic (growth, margins, free cash flow) is done here, not by the model.
"""

from dataclasses import dataclass
from datetime import date

ANNUAL_FORMS = ("10-K", "20-F", "40-F")

# Companies tag the same line in different ways. The first tag with a value for a period wins.
FLOWS = {
    "Revenue": [
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "RevenuesNetOfInterestExpense",
        "SalesRevenueNet",
        "Revenue",
    ],
    "Operating income": ["OperatingIncomeLoss", "ProfitLossFromOperatingActivities"],
    "Net income": ["NetIncomeLoss", "ProfitLossAttributableToOwnersOfParent", "ProfitLoss"],
    "Diluted EPS": ["EarningsPerShareDiluted", "DilutedEarningsLossPerShare"],
    "Operating cash flow": [
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
        "CashFlowsFromUsedInOperatingActivities",
    ],
    "Capital expenditure": [
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
        "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities",
    ],
}
BALANCES = {
    "Total assets": ["Assets"],
    "Total liabilities": ["Liabilities"],
    "Shareholders' equity": [
        "StockholdersEquity",
        "EquityAttributableToOwnersOfParent",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "Equity",
    ],
    "Cash and equivalents": [
        "CashAndCashEquivalentsAtCarryingValue",
        "CashAndCashEquivalents",
    ],
    "Long-term debt": ["LongTermDebt", "LongTermDebtNoncurrent"],
}
PER_SHARE = {"Diluted EPS"}


@dataclass(frozen=True)
class Figure:
    value: float
    unit: str
    accession: str
    filed: str


@dataclass(frozen=True)
class Summary:
    text: str
    accessions: tuple[str, ...]
    latest_year_end: str | None


def _days(row: dict) -> int:
    return (date.fromisoformat(row["end"]) - date.fromisoformat(row["start"])).days


def _is_year(row: dict) -> bool:
    return (
        "start" in row
        and 340 <= _days(row) <= 380
        and row["form"].removesuffix("/A") in ANNUAL_FORMS
    )


def _is_quarter(row: dict) -> bool:
    return "start" in row and 80 <= _days(row) <= 100 and row["form"].removesuffix("/A") == "10-Q"


def _is_balance(row: dict) -> bool:
    return "start" not in row


def _currency(facts: dict) -> str | None:
    """The currency the company reports total assets in, preferring its latest filing."""
    units: dict[str, tuple] = {}
    for taxonomy in ("us-gaap", "ifrs-full"):
        tag = facts.get("facts", {}).get(taxonomy, {}).get("Assets", {})
        for unit, rows in tag.get("units", {}).items():
            # Some foreign filers add a one-year US dollar translation. The longer series
            # is the currency they really report in.
            score = (max(row["end"] for row in rows), len(rows))
            units[unit] = max(units.get(unit, score), score)
    return max(units, key=lambda unit: units[unit]) if units else None


def _series(facts: dict, tags: list[str], unit: str, keep) -> dict[str, Figure]:
    """Map each period's end date to its figure, as last reported."""
    result: dict[str, Figure] = {}
    for tag in tags:
        found: dict[str, Figure] = {}
        for taxonomy in ("us-gaap", "ifrs-full"):
            rows = facts.get("facts", {}).get(taxonomy, {}).get(tag, {}).get("units", {})
            for row in rows.get(unit, []):
                if not keep(row):
                    continue
                current = found.get(row["end"])
                if current is None or row["filed"] >= current.filed:
                    found[row["end"]] = Figure(row["val"], unit, row["accn"], row["filed"])
        for end, figure in found.items():
            result.setdefault(end, figure)
    return result


def _money(value: float, unit: str) -> str:
    for size, suffix in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if abs(value) >= size:
            return f"{value / size:,.2f} {suffix} {unit}"
    return f"{value:,.0f} {unit}"


def _show(name: str, figure: Figure) -> str:
    if name in PER_SHARE:
        return f"{figure.value:,.2f} {figure.unit}"
    return _money(figure.value, figure.unit)


def _percent(value: float) -> str:
    return f"{value * 100:+.1f}%"


def _period_lines(
    ends: list[str], flows: dict[str, dict[str, Figure]], label: str, used: set[str]
) -> list[str]:
    """Describe the periods in `ends`, newest first, each compared with the one a year before."""
    lines = []
    for end in ends:
        lines.append(f"{label} ended {end}:")
        for name, series in flows.items():
            figure = series.get(end)
            if figure is None:
                lines.append(f"- {name}: not in the SEC's data")
                continue
            used.add(figure.accession)
            line = f"- {name}: {_show(name, figure)}"
            before = _year_before(series, end)
            if before is not None and before.value > 0:
                line += f" ({_percent(figure.value / before.value - 1)} from a year earlier)"
            lines.append(line)
        revenue = flows["Revenue"].get(end)
        if revenue and revenue.value > 0:
            for name in ("Operating income", "Net income"):
                if figure := flows[name].get(end):
                    margin = figure.value / revenue.value * 100
                    lines.append(f"- {name} margin: {margin:.1f}% of revenue")
        cash, spent = (
            flows.get("Operating cash flow", {}).get(end),
            flows.get("Capital expenditure", {}).get(end),
        )
        if cash and spent:
            free = _money(cash.value - spent.value, cash.unit)
            lines.append(f"- Free cash flow (operating cash flow less capital expenditure): {free}")
    return lines


def _year_before(series: dict[str, Figure], end: str) -> Figure | None:
    for other, figure in series.items():
        if 350 <= (date.fromisoformat(end) - date.fromisoformat(other)).days <= 380:
            return figure
    return None


def summarize(facts: dict, years: int = 3) -> Summary | None:
    """Annual figures, the latest quarter if it is newer, and the latest balance sheet."""
    currency = _currency(facts)
    if currency is None:
        return None

    def unit_of(name: str) -> str:
        return f"{currency}/shares" if name in PER_SHARE else currency

    annual = {n: _series(facts, tags, unit_of(n), _is_year) for n, tags in FLOWS.items()}
    quarterly = {n: _series(facts, tags, unit_of(n), _is_quarter) for n, tags in FLOWS.items()}
    balances = {n: _series(facts, tags, currency, _is_balance) for n, tags in BALANCES.items()}

    used: set[str] = set()
    lines = [f"Reporting currency: {currency}", ""]

    # Net income is the one line nearly every company tags, so it sets the periods.
    year_ends = sorted(annual["Net income"], reverse=True)[:years]
    lines += _period_lines(year_ends, annual, "Fiscal year", used)

    quarter_ends = sorted(quarterly["Net income"], reverse=True)[:1]
    if quarter_ends and (not year_ends or quarter_ends[0] > year_ends[0]):
        # 10-Qs give cash flow for the year to date, not for the quarter.
        names = ("Revenue", "Operating income", "Net income", "Diluted EPS")
        flows = {name: quarterly[name] for name in names}
        lines += ["", *_period_lines(quarter_ends, flows, "Latest quarter", used)]
    elif year_ends:
        lines += ["", "No quarter after that fiscal year has been reported yet."]

    balance_ends = sorted(balances["Total assets"], reverse=True)[:1]
    if balance_ends:
        lines += ["", f"Balance sheet on {balance_ends[0]}:"]
        for name, series in balances.items():
            figure = series.get(balance_ends[0])
            if figure is None:
                lines.append(f"- {name}: not in the SEC's data")
                continue
            used.add(figure.accession)
            lines.append(f"- {name}: {_money(figure.value, figure.unit)}")

    if not year_ends and not balance_ends:
        return None
    return Summary(
        text="\n".join(lines),
        accessions=tuple(sorted(used)),
        latest_year_end=year_ends[0] if year_ends else None,
    )
