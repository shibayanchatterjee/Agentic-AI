"""Client for the SEC's free EDGAR data."""

import asyncio
import time
from dataclasses import dataclass

import httpx

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
DOCUMENT_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{document}"

# The SEC allows at most 10 requests per second.
MIN_SECONDS_BETWEEN_REQUESTS = 0.12

REPORT_FORMS = ("10-K", "10-Q", "8-K", "20-F", "40-F", "6-K", "DEF 14A")


class SecError(Exception):
    """A problem to show the user, such as an unknown ticker or a refused request."""


@dataclass(frozen=True)
class Company:
    cik: int
    name: str
    ticker: str


@dataclass(frozen=True)
class Filing:
    accession: str
    form: str
    filed: str
    period: str
    url: str


class SecClient:
    def __init__(self, user_agent: str, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(
            headers={"User-Agent": user_agent}, timeout=60, transport=transport
        )
        self._cache: dict[str, httpx.Response] = {}
        self._lock = asyncio.Lock()
        self._last_request = 0.0

    async def close(self) -> None:
        await self._http.aclose()

    async def _get(self, url: str) -> httpx.Response:
        async with self._lock:
            if url in self._cache:
                return self._cache[url]
            wait = self._last_request + MIN_SECONDS_BETWEEN_REQUESTS - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                response = await self._http.get(url)
            except httpx.HTTPError as error:
                raise SecError(
                    f"Could not reach the SEC ({type(error).__name__}): {url}"
                ) from error
            finally:
                self._last_request = time.monotonic()
            if response.status_code in (403, 429):
                raise SecError(
                    f"The SEC refused the request (HTTP {response.status_code}). Check that "
                    "SEC_USER_AGENT holds your name and email, wait a few minutes, and try again."
                )
            if response.status_code == 404:
                raise SecError(f"The SEC has no data at {url}")
            if response.status_code != 200:
                raise SecError(f"The SEC returned HTTP {response.status_code} for {url}")
            self._cache[url] = response
            return response

    async def find_company(self, symbol: str) -> Company:
        """Find a company by ticker, or by its SEC number (CIK) if `symbol` is all digits."""
        symbol = symbol.strip().upper()
        if symbol.isdigit():
            data = (await self._get(SUBMISSIONS_URL.format(cik=int(symbol)))).json()
            tickers = data.get("tickers") or [symbol]
            return Company(int(symbol), data["name"], tickers[0])
        # The SEC writes share classes with a dash: BRK-B, not BRK.B.
        wanted = symbol.replace(".", "-")
        for row in (await self._get(TICKERS_URL)).json().values():
            if row["ticker"].upper() == wanted:
                return Company(int(row["cik_str"]), row["title"], wanted)
        raise SecError(
            f"No SEC filer has the ticker {symbol}. "
            "Only companies that file with the SEC are covered."
        )

    async def company_facts(self, company: Company) -> dict:
        return (await self._get(FACTS_URL.format(cik=company.cik))).json()

    async def filings(self, company: Company) -> list[Filing]:
        """Recent reports, newest first. Insider trades and similar notices are left out."""
        data = (await self._get(SUBMISSIONS_URL.format(cik=company.cik))).json()
        recent = data["filings"]["recent"]
        rows = zip(
            recent["accessionNumber"],
            recent["form"],
            recent["filingDate"],
            recent["reportDate"],
            recent["primaryDocument"],
            strict=True,
        )
        return [
            Filing(
                accession=accession,
                form=form,
                filed=filed,
                period=period,
                url=DOCUMENT_URL.format(
                    cik=company.cik, folder=accession.replace("-", ""), document=document
                ),
            )
            for accession, form, filed, period, document in rows
            if form.removesuffix("/A") in REPORT_FORMS and document
        ]

    async def document(self, filing: Filing) -> str:
        return (await self._get(filing.url)).text
