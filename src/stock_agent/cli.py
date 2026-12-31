"""Command line: `stock-agent AAPL "How fast is revenue growing?"`"""

import argparse
import asyncio
import os
import sys

from dotenv import find_dotenv, load_dotenv
from pydantic_ai import Agent
from pydantic_ai.exceptions import (
    AgentRunError,
    ModelAPIError,
    ModelNotFoundError,
    ModelRequestRejectedError,
)
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.providers.ollama import OllamaProvider
from pydantic_ai.usage import UsageLimits

from .agent import Research, build_agent
from .sec import SecClient, SecError

DEFAULT_MODEL = "qwen3.5:4b"
DEFAULT_BASE_URL = "http://localhost:11434/v1"
MAX_MODEL_CALLS = 12


async def ask(
    agent: Agent[Research, str], research: Research, question: str, history: list[ModelMessage]
) -> list[ModelMessage]:
    """Print the answer and the filings behind it, and return the updated conversation."""
    result = await agent.run(
        question,
        deps=research,
        message_history=history,
        usage_limits=UsageLimits(request_limit=MAX_MODEL_CALLS),
    )
    print(f"\n{result.output.strip()}\n")
    for note in research.notes:
        print(f"Note: {note}\n")
    if research.sources:
        print("Filings used:")
        for url, label in research.sources.items():
            print(f"- {label}: {url}")
        print()
    return result.all_messages()


def explain(error: AgentRunError, model: str, base_url: str) -> str:
    if isinstance(error, ModelNotFoundError):
        return f"Ollama does not have the model {model}. Get it with: ollama pull {model}"
    if isinstance(error, ModelAPIError) and not isinstance(error, ModelRequestRejectedError):
        return f"Could not reach Ollama at {base_url}. Is it running?"
    return f"The model could not finish: {error}"


async def run(args: argparse.Namespace) -> int:
    user_agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if "@" not in user_agent or user_agent.endswith("@example.com"):
        print(
            "Set SEC_USER_AGENT to your name and email, for example in a .env file. "
            "The SEC requires it. See .env.example.",
            file=sys.stderr,
        )
        return 2
    base_url = os.environ.get("OLLAMA_BASE_URL") or DEFAULT_BASE_URL
    model = args.model or os.environ.get("STOCK_AGENT_MODEL") or DEFAULT_MODEL
    agent = build_agent(OllamaModel(model, provider=OllamaProvider(base_url=base_url)))
    sec = SecClient(user_agent)
    try:
        research = Research(await sec.find_company(args.ticker), sec)
        print(f"{research.company.name} ({research.company.ticker}), using {model}")
        if args.question:
            await ask(agent, research, args.question, [])
            return 0
        print("Ask a question, or press Enter on an empty line to quit.")
        history: list[ModelMessage] = []
        while question := input("> ").strip():
            research.sources.clear()
            research.notes.clear()
            try:
                history = await ask(agent, research, question, history)
            except AgentRunError as error:
                print(explain(error, model, base_url), file=sys.stderr)
        return 0
    except SecError as error:
        print(error, file=sys.stderr)
    except AgentRunError as error:
        print(explain(error, model, base_url), file=sys.stderr)
    except EOFError:
        return 0
    finally:
        await sec.close()
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="stock-agent", description=__doc__)
    parser.add_argument("ticker", help="a ticker such as AAPL, or the company's SEC number (CIK)")
    parser.add_argument("question", nargs="?", help="leave out to ask several questions")
    parser.add_argument("--model", help=f"an Ollama model (default: {DEFAULT_MODEL})")
    args = parser.parse_args()
    # Look for .env from the current folder upwards, not next to the installed package.
    load_dotenv(find_dotenv(usecwd=True))
    # Keep Pydantic AI from printing its banner and from checking for updates online.
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
    # Windows terminals can default to an encoding that lacks characters found in filings.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        return asyncio.run(run(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
