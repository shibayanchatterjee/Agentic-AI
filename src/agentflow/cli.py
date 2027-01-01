"""Run workflows that are saved as JSON files, or start the engine."""

import argparse
import asyncio
import json
import logging
import os
import secrets
import sys
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from pydantic import ValidationError

from .runner import Step, run_workflow
from .store import Store
from .workflow import Workflow

EXAMPLES = Path(__file__).parent / "examples"


def data_folder() -> Path:
    folder = Path(os.environ.get("AGENTFLOW_DATA") or Path.home() / ".agentflow")
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def read_token(folder: Path) -> str:
    """The password for the engine's API, made the first time the engine starts."""
    path = folder / "token"
    if not path.exists():
        path.touch(mode=0o600)
        path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def open_store(folder: Path) -> Store:
    """Open the saved workflows. The very first time, add the examples."""
    path = folder / "agentflow.db"
    is_new = not path.exists()
    store = Store(path)
    if is_new:
        for example in EXAMPLES.glob("*.json"):
            store.save(load(example))
    return store


def load(path: str | Path) -> Workflow:
    try:
        return Workflow.model_validate_json(Path(path).read_text(encoding="utf-8"))
    except OSError as error:
        raise SystemExit(f"Could not open {path}: {error.strerror}") from error
    except ValidationError as error:
        problems = "\n".join(f"- {problem['msg']}" for problem in error.errors())
        raise SystemExit(f"{path} is not a valid workflow:\n{problems}") from error


def parse_input(pairs: list[str]) -> dict:
    values = {}
    for pair in pairs:
        name, equals, text = pair.partition("=")
        if not equals:
            raise SystemExit(f"Write inputs as name=value, not {pair!r}")
        try:
            values[name] = json.loads(text)
        except ValueError:
            values[name] = text
    return values


def show(step: Step) -> None:
    if step.status == "running":
        print(f"{step.block}: running...", flush=True)
        return
    print(f"{step.block}: {step.error or step.status}")
    for output in step.output if isinstance(step.output, list) else [step.output]:
        if isinstance(output, dict) and "text" in output:
            print(f"\n{output['text']}\n")
            for source in output.get("sources", []):
                print(f"- {source['label']}: {source['url']}")
            for note in output.get("notes", []):
                print(f"Note: {note}")
        elif output is not None:
            text = json.dumps(output, ensure_ascii=False)
            print(f"  {text[:500]}{'...' if len(text) > 500 else ''}")


def serve(port: int, open_editor: bool) -> None:
    import threading
    import webbrowser

    import uvicorn

    from .api import create_app

    folder = data_folder()
    token = read_token(folder)
    # The part after # never leaves the browser. The editor reads the token from it.
    address = f"http://127.0.0.1:{port}/#token={token}"
    print(f"Editor: {address}")
    print(f"Data:   {folder}")
    print("Keep this window open. Press Ctrl+C to stop the engine.")
    if open_editor:
        timer = threading.Timer(1.5, webbrowser.open, [address])
        timer.daemon = True
        timer.start()
    logging.basicConfig(format="%(asctime)s %(message)s")
    # Only our own messages: HTTP libraries log full addresses, which can hold secrets.
    logging.getLogger("agentflow").setLevel(logging.INFO)
    # 127.0.0.1 keeps the engine off the network until there is proper sign-in.
    uvicorn.run(
        create_app(open_store(folder), token),
        host="127.0.0.1",
        port=port,
        log_level="warning",
    )


def main() -> int:
    parser = argparse.ArgumentParser(prog="agentflow", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run a workflow file once and print each block's result")
    run.add_argument("file")
    run.add_argument("--input", action="append", default=[], metavar="NAME=VALUE")
    server = commands.add_parser("serve", help="start the engine and open the editor")
    server.add_argument("--port", type=int, default=8484)
    server.add_argument("--no-browser", action="store_true", help="do not open the editor")
    args = parser.parse_args()

    load_dotenv(find_dotenv(usecwd=True))
    os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
    os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.command == "serve":
            serve(args.port, not args.no_browser)
            return 0
        status = asyncio.run(run_workflow(load(args.file), parse_input(args.input), show))
        return 0 if status == "succeeded" else 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
