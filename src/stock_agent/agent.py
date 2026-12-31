"""The agent: a model, its instructions, and the tools it can call."""

from dataclasses import dataclass, field

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from .figures import unsupported
from .financials import ANNUAL_FORMS, summarize
from .passages import html_to_text, search
from .sec import Company, Filing, SecClient, SecError

INSTRUCTIONS = """\
You answer questions about one company, using its filings with the US Securities and Exchange \
Commission (SEC). Someone will use your answer to research the stock.

- Look things up with the tools before you answer. Never state a figure from memory.
- For numbers such as revenue, profit, cash flow or debt, call get_financials.
- For anything in words, such as risks, products, strategy or lawsuits, call list_filings, then \
search_filing on the latest 10-K (or 20-F or 40-F for a foreign company).
- Copy figures exactly as the tools give them, with the period they cover. Do not do arithmetic, \
and do not convert currencies.
- If the tools do not have the answer, say that you could not find it. Do not guess. You have no \
share prices, news or analyst estimates.
- Do not tell the person to buy or sell.
- Answer the question first, in a few short sentences or a short list.
"""


@dataclass
class Research:
    """What one conversation is about, and what the latest answer drew on."""

    company: Company
    sec: SecClient
    sources: dict[str, str] = field(default_factory=dict)
    notes: set[str] = field(default_factory=set)

    def cite(self, filing: Filing) -> None:
        self.sources[filing.url] = f"{filing.form} filed {filing.filed}"


async def get_financials(ctx: RunContext[Research]) -> str:
    """Get the company's reported revenue, profit, EPS, cash flow, margins and balance sheet.

    Covers the last three fiscal years and the latest quarter, with growth rates.
    """
    research = ctx.deps
    try:
        summary = summarize(await research.sec.company_facts(research.company))
        filings = await research.sec.filings(research.company)
    except SecError as error:
        return f"Not available: {error}"
    if summary is None:
        return "The SEC has no structured financial data for this company."
    for filing in filings:
        if filing.accession in summary.accessions:
            research.cite(filing)
    # The structured data can lag behind the filings, which would pass off old figures as current.
    newest = next((f for f in filings if f.form in ANNUAL_FORMS), None)
    if newest and newest.period > (summary.latest_year_end or ""):
        covered = summary.latest_year_end or "none"
        research.notes.add(
            f"The SEC's data tables stop at fiscal year end {covered}, but a {newest.form} for the "
            f"year ended {newest.period} exists. Check that the answer uses it: {newest.url}"
        )
        return (
            f"OLDER FIGURES, not the latest fiscal year:\n\n{summary.text}\n\n"
            f"WARNING: the latest fiscal year ended {newest.period} and is missing above. Now call "
            f"search_filing with accession {newest.accession} to find its figures. If you cannot "
            "find them, say so, and give the older figures with their year."
        )
    return summary.text


async def list_filings(ctx: RunContext[Research], form: str | None = None) -> str:
    """List the company's most recent filings, newest first.

    Args:
        form: Only this type, such as 10-K (annual), 10-Q (quarterly) or 8-K (news). Omit for all.
    """
    try:
        filings = await ctx.deps.sec.filings(ctx.deps.company)
    except SecError as error:
        return f"Not available: {error}"
    if form:
        filings = [f for f in filings if f.form.upper() == form.strip().upper()]
    if not filings:
        return "No filings of that type. Call list_filings without a form to see what exists."
    return "\n".join(
        f"accession {f.accession}: {f.form}, filed {f.filed}, for period {f.period or 'n/a'}"
        for f in filings[:12]
    )


async def search_filing(ctx: RunContext[Research], accession: str, query: str) -> str:
    """Search the text of one filing and get the passages that match best.

    Args:
        accession: The filing's accession number, from list_filings.
        query: A few keywords, such as "supply chain risk" or "revenue by segment".
    """
    research = ctx.deps
    try:
        filings = await research.sec.filings(research.company)
        filing = next((f for f in filings if f.accession == accession.strip()), None)
        if filing is None:
            raise ModelRetry(
                f"{accession!r} is not one of this company's filings. Use an accession number "
                "from list_filings."
            )
        found = search(html_to_text(await research.sec.document(filing)), query)
    except SecError as error:
        return f"Not available: {error}"
    if not found:
        return "Nothing in this filing matches. Try other keywords or another filing."
    research.cite(filing)
    return f"From the {filing.form} filed {filing.filed}:\n\n" + "\n\n[...]\n\n".join(found)


def build_agent(model: Model | str) -> Agent[Research, str]:
    agent = Agent(
        model,
        deps_type=Research,
        output_type=str,
        instructions=INSTRUCTIONS,
        tools=[get_financials, list_filings, search_filing],
        model_settings=ModelSettings(temperature=0),
        retries=2,
    )

    @agent.instructions
    def about(ctx: RunContext[Research]) -> str:
        return f"The company is {ctx.deps.company.name} (ticker {ctx.deps.company.ticker})."

    @agent.output_validator
    def must_use_lookups(ctx: RunContext[Research], answer: str) -> str:
        # Small models sometimes answer from memory. Follow-ups can rely on earlier lookups.
        parts = [part for message in ctx.messages for part in message.parts]
        returns = [str(part.content) for part in parts if part.part_kind == "tool-return"]
        if not returns:
            raise ModelRetry(
                "Look this up with the tools first, then answer from what they return."
            )
        questions = [str(part.content) for part in parts if part.part_kind == "user-prompt"]
        if missing := unsupported(answer, "\n".join(returns + questions)):
            figures = ", ".join(missing)
            if ctx.retry == 0:
                raise ModelRetry(
                    f"These figures are not in what the tools returned: {figures}. Write the "
                    "answer again without them, and do not mention this correction."
                )
            ctx.deps.notes.add(f"These figures were not found in the filings used: {figures}")
        return answer

    return agent
