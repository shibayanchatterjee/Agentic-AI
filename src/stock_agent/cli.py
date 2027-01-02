"""Command line: `stock-agent AAPL "How fast is revenue growing?"`"""

import argparse
import asyncio
import os
import sys

from dotenv import find_dotenv, load_dotenv
from pydantic_ai import Agent
from pydantic_ai.exceptions import AgentRunError
from pydantic_ai.messages import ModelMessage
from pydantic_ai.usage import UsageLimits

from .agent import Research, build_agent
from .sec import SecClient, SecError
from .settings import DEFAULT_MODEL, explain, model_name, ollama_model, sec_contact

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


async def run(args: argparse.Namespace) -> int:
    contact = sec_contact()
    if contact is None:
        print(
            "Set SEC_USER_AGENT to your name and email, for example in a .env file. "
            "The SEC requires it. See .env.example.",
            file=sys.stderr,
        )
        return 2
    model = model_name(args.model)
    agent = build_agent(ollama_model(model))
    sec = SecClient(contact)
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
                print(explain(error, model), file=sys.stderr)
        return 0
    except SecError as error:
        print(error, file=sys.stderr)
    except AgentRunError as error:
        print(explain(error, model), file=sys.stderr)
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
