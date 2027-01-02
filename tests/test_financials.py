from conftest import FACTS, facts, year

from stock_agent.financials import summarize


def test_computes_growth_and_margins():
    text = summarize(FACTS).text
    assert "Fiscal year ended 2025-12-31:\n- Revenue: 100.00 billion USD (+25.0%" in text
    assert "Net income margin: 20.0% of revenue" in text
    assert "Total assets: 300.00 billion USD" in text


def test_says_when_a_figure_is_missing():
    assert "Operating cash flow: not in the SEC's data" in summarize(FACTS).text


def test_restated_figure_replaces_the_original():
    data = facts(
        NetIncomeLoss=[
            year("2025-12-31", 7e9, "new", "2027-02-01"),
            year("2025-12-31", 5e9, "old", "2026-02-01"),
        ],
        Assets=[dict(end="2025-12-31", val=1e9, accn="new", filed="2027-02-01", form="10-K")],
    )
    summary = summarize(data)
    assert "Net income: 7.00 billion" in summary.text
    assert summary.accessions == ("new",)


def test_ignores_quarters_inside_an_annual_report():
    quarter = year("2025-12-31", 1e9) | {"start": "2025-10-01"}
    data = facts(NetIncomeLoss=[year("2025-12-31", 5e9), quarter], Assets=FACTS_ASSETS)
    assert "Net income: 5.00 billion" in summarize(data).text


def test_no_growth_rate_from_a_loss():
    data = facts(
        NetIncomeLoss=[year("2024-12-31", -5e9), year("2025-12-31", 5e9)], Assets=FACTS_ASSETS
    )
    assert "Net income: 5.00 billion USD\n" in summarize(data).text


def test_latest_quarter_shown_only_when_newer_than_the_annual_report():
    def quarter(start, end):
        return dict(start=start, end=end, val=3e9, accn="q", filed="2026-05-01", form="10-Q")

    old = facts(
        NetIncomeLoss=[year("2025-12-31", 5e9), quarter("2025-07-01", "2025-09-30")],
        Assets=FACTS_ASSETS,
    )
    new = facts(
        NetIncomeLoss=[year("2025-12-31", 5e9), quarter("2026-01-01", "2026-03-31")],
        Assets=FACTS_ASSETS,
    )
    assert "Latest quarter" not in summarize(old).text
    assert "Latest quarter ended 2026-03-31" in summarize(new).text


def test_uses_home_currency_over_a_convenience_translation():
    def assets(end):
        return dict(end=end, val=1e9, accn="a", filed="2026-02-01", form="20-F")

    data = facts(
        NetIncomeLoss={"TWD": [year("2025-12-31", 30e9)], "USD": [year("2025-12-31", 1e9)]},
        Assets={
            "USD": [assets("2025-12-31")],
            "TWD": [assets("2024-12-31"), assets("2025-12-31")],
        },
    )
    assert "Net income: 30.00 billion TWD" in summarize(data).text


def test_no_data():
    assert summarize({"facts": {}}) is None


FACTS_ASSETS = FACTS["facts"]["us-gaap"]["Assets"]["units"]["USD"]
