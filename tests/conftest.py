import httpx
import pytest

from stock_agent.agent import Research
from stock_agent.sec import Company, SecClient

FILING_HTML = """<html><head><title>x</title></head><body>
<ix:header><p>hidden machine data about tariffs</p></ix:header>
<div><span>R</span><span>isk Factors</span></div>
<p>Our single supplier in Ohio makes every widget we sell.</p>
<table><tr><td><div>Widgets</div></td><td><div>$70</div></td></tr></table></body></html>"""


def year(end: str, val: float, accn: str = "0000000001-26-000001", filed: str = "2026-02-01"):
    start = f"{int(end[:4])}-01-01"
    return dict(start=start, end=end, val=val, accn=accn, filed=filed, form="10-K")


def facts(**tags) -> dict:
    """Company facts in the SEC's layout, from {tag: rows} or {tag: {unit: rows}}."""
    return {
        "facts": {
            "us-gaap": {
                tag: {"units": rows if isinstance(rows, dict) else {"USD": rows}}
                for tag, rows in tags.items()
            }
        }
    }


FACTS = facts(
    Revenues=[year("2024-12-31", 80e9), year("2025-12-31", 100e9)],
    NetIncomeLoss=[year("2024-12-31", 8e9), year("2025-12-31", 20e9)],
    Assets=[dict(end="2025-12-31", val=300e9, accn="0000000001-26-000001", filed="2026-02-01",
                 form="10-K")],
)  # fmt: skip

SUBMISSIONS = {
    "name": "Widget Corp",
    "tickers": ["WDGT"],
    "filings": {
        "recent": {
            "accessionNumber": ["0000000001-26-000009", "0000000001-26-000001"],
            "form": ["4", "10-K"],
            "filingDate": ["2026-03-01", "2026-02-01"],
            "reportDate": ["", "2025-12-31"],
            "primaryDocument": ["form4.xml", "annual.htm"],
        }
    },
}


@pytest.fixture
def requests():
    return []


@pytest.fixture
def research(requests):
    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        path = request.url.path
        if path == "/files/company_tickers.json":
            return httpx.Response(
                200, json={"0": {"cik_str": 1, "ticker": "WDG-T", "title": "Widget Corp"}}
            )
        if path == "/submissions/CIK0000000001.json":
            return httpx.Response(200, json=SUBMISSIONS)
        if path == "/api/xbrl/companyfacts/CIK0000000001.json":
            return httpx.Response(200, json=FACTS)
        if path == "/Archives/edgar/data/1/000000000126000001/annual.htm":
            return httpx.Response(200, text=FILING_HTML)
        return httpx.Response(403 if "blocked" in path or path.endswith("99.json") else 404)

    sec = SecClient("Test Person test@test.invalid", httpx.MockTransport(handle))
    return Research(Company(1, "Widget Corp", "WDGT"), sec)
