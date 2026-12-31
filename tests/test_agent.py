import asyncio

import pytest
from conftest import SUBMISSIONS
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from stock_agent import cli
from stock_agent.agent import build_agent
from stock_agent.passages import html_to_text, search
from stock_agent.sec import SecError


def scripted(*steps):
    """A stand-in model that plays `steps`: text is an answer, a tuple is a tool call."""
    remaining = list(steps)
    seen = []

    def reply(messages, info):
        seen.append(messages[-1])
        step = remaining.pop(0)
        part = TextPart(step) if isinstance(step, str) else ToolCallPart(*step)
        return ModelResponse(parts=[part])

    return FunctionModel(reply), seen


def returned(message) -> str:
    return "\n".join(str(part.content) for part in message.parts)


def test_answers_from_financials_and_cites_the_filing(research):
    model, seen = scripted(("get_financials", {}), "Revenue was 100.00 billion USD.")
    result = asyncio.run(build_agent(model).run("Revenue?", deps=research))
    assert "Revenue: 100.00 billion USD" in returned(seen[1])
    assert "WARNING" not in returned(seen[1])
    assert result.output == "Revenue was 100.00 billion USD."
    assert list(research.sources.values()) == ["10-K filed 2026-02-01"]


def test_warns_when_a_newer_annual_report_exists(research, monkeypatch):
    monkeypatch.setitem(SUBMISSIONS["filings"]["recent"], "reportDate", ["", "2026-12-31"])
    model, seen = scripted(("get_financials", {}), "ok")
    asyncio.run(build_agent(model).run("Revenue?", deps=research))
    assert returned(seen[1]).startswith("WARNING: these figures are out of date")


def test_searches_a_filing(research):
    call = {"accession": "0000000001-26-000001", "query": "supplier risks"}
    model, seen = scripted(("list_filings", {}), ("search_filing", call), "One supplier.")
    asyncio.run(build_agent(model).run("Risks?", deps=research))
    assert "10-K, filed 2026-02-01" in returned(seen[1])
    assert "form 4" not in returned(seen[1]).lower()
    assert "single supplier in Ohio" in returned(seen[2])


def test_made_up_accession_is_sent_back_to_the_model(research):
    call = {"accession": "0000000009-99-999999", "query": "risk"}
    model, seen = scripted(("search_filing", call), ("get_financials", {}), "ok")
    asyncio.run(build_agent(model).run("Risks?", deps=research))
    assert "not one of this company's filings" in returned(seen[1])


def test_answer_from_memory_is_rejected_but_follow_ups_are_fine(research):
    model, seen = scripted("From memory: 5.", ("get_financials", {}), "100.", "Yes, 100.")
    agent = build_agent(model)
    first = asyncio.run(agent.run("Revenue?", deps=research))
    assert "Look this up" in returned(seen[1])
    assert first.output == "100."
    second = asyncio.run(agent.run("Sure?", deps=research, message_history=first.all_messages()))
    assert second.output == "Yes, 100."


def test_finds_companies_and_identifies_itself(research, requests):
    async def look_up():
        by_ticker = await research.sec.find_company("wdg.t")
        by_number = await research.sec.find_company("1")
        return by_ticker, by_number

    by_ticker, by_number = asyncio.run(look_up())
    assert by_ticker.cik == by_number.cik == 1
    assert requests[0].headers["user-agent"] == "Test Person test@test.invalid"


@pytest.mark.parametrize(
    "symbol, message", [("NOPE", "No SEC filer has the ticker"), ("99", "SEC_USER_AGENT")]
)
def test_lookup_errors_are_explained(research, symbol, message):
    with pytest.raises(SecError, match=message):
        asyncio.run(research.sec.find_company(symbol))


def test_filing_text_joins_split_words_and_skips_hidden_data():
    from conftest import FILING_HTML

    text = html_to_text(FILING_HTML)
    assert "Risk Factors" in text
    assert "Widgets $70" in text
    assert "hidden" not in text


def test_search_ranks_the_matching_passage_first():
    text = "\n".join(["Weather was mild all year. " * 40, "Lawsuits over widgets. " * 40] * 1)
    assert "Lawsuits" in search(text, "lawsuit", limit=1)[0]
    assert search(text, "cryptocurrency") == []


def test_cli_needs_a_contact(monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SEC_USER_AGENT", "Your Name you@example.com")
    monkeypatch.setattr("sys.argv", ["stock-agent", "AAPL", "hi"])
    assert cli.main() == 2
    assert "SEC_USER_AGENT" in capsys.readouterr().err
