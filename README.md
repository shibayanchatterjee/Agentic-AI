# Agentic-AI

An app for building workflows out of connected blocks, where some blocks are AI agents. Everything
runs on your own computer, including the AI model, through [Ollama](https://ollama.com).

- **Done:** a visual editor, the engine that runs workflows, and a
  [stock research agent](#stock-research-agent).
- **Next:** installers for Windows and Linux.

## Set up (Windows, in PowerShell)

1. Install [Ollama](https://ollama.com/download) and [uv](https://docs.astral.sh/uv/), then get a
   model:

   ```powershell
   ollama pull qwen3.5:4b
   ```

   This model is about 3.3 GB. If your computer has memory to spare, `qwen3.5:9b` (about 6.6 GB)
   may give better answers. Set `STOCK_AGENT_MODEL` to match in the next step.

2. In this folder, copy the settings file, open it, and put in your name and email. The stock
   research agent needs them, because the SEC requires them from automated tools.

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

3. In Ollama's settings, raise the context length to at least 16k. With less than 24 GB of video
   memory, Ollama defaults to 4k. That is too small to hold the filing passages, so the model would
   lose part of what it read.

## Build and run workflows

```powershell
uv run agentflow serve
```

This starts the engine and opens the editor in your browser. The first time, it has one example, a
morning summary of three stocks.

- **Add a block** by clicking it on the left, or dragging it onto the canvas.
- **Connect blocks** by dragging from the dot on one block's right side to the next block's left.
- **Set up a block** by selecting it. "Insert a value" lists what earlier blocks provide.
- **Run** saves the workflow and runs it. Select a block to see its result.
- **See earlier runs** by clicking an empty part of the canvas.

Keep the PowerShell window open. Workflows run only while the engine is running, and times missed
while it was off are not caught up. Your workflows are kept in `.agentflow` in your home folder.

Only this computer can connect, and the address the engine prints includes a private token. Do not
share that address.

You can also run a workflow file without the editor:

```powershell
uv run agentflow run src/agentflow/examples/morning-stocks.json
```

### Blocks

| Type | What it does | Output |
| --- | --- | --- |
| `manual_trigger` | Starts when you run it | Its `input` values |
| `schedule_trigger` | Starts at a time of day, on chosen days | Its `input` values |
| `web_request` | Calls a web address | `status`, `body` |
| `condition` | Follows its `true` or `false` connections | `result` |
| `llm` | Sends one prompt to the model | `text` |
| `agent` | Works on a task, and can read the sites you allow | `text`, `pages` |
| `stock_research` | Answers a question about a company from its SEC filings | `text`, `sources`, `notes` |

### Passing data between blocks

Write `{{ block_name.field }}` in any setting to use an earlier block's output. To run a block once
per item in a list, tick that option and use `{{ item }}` for the current one.
[The example](src/agentflow/examples/morning-stocks.json) does both.

Keep passwords and API keys out of workflow files. Put `AGENTFLOW_SECRET_MYKEY=...` in `.env`, and
write `{{ secrets.MYKEY }}` in the workflow.

## Stock research agent

Ask questions about a company's stock and get answers taken from its filings with the US Securities
and Exchange Commission (SEC). It runs on your own computer with [Ollama](https://ollama.com), and
is built with [Pydantic AI](https://pydantic.dev/docs/ai/).

It covers companies that file with the SEC. It has no share prices or news yet, and it does not
give investment advice. Check important figures against the filings it links to.

### Use

```powershell
uv run stock-agent AAPL "How fast is revenue growing?"
uv run stock-agent AAPL          # ask several questions in a row
uv run stock-agent MSFT "What are the main risks?" --model qwen3.5:9b
```

### How it works

The model decides which of three tools to call:

| Tool | What it returns |
| --- | --- |
| `get_financials` | Three fiscal years, the latest quarter and the balance sheet. Growth and margins are computed in code, not by the model. |
| `list_filings` | Recent annual, quarterly and news filings |
| `search_filing` | The passages of one filing that best match some keywords |

An answer given without any lookup is sent back to the model. The list of filings under each answer
comes from the tools, so the model cannot invent a source.

Amounts and percentages in an answer are compared with what the tools returned. If one does not
match, the model is asked to fix it, and if it still does not, the answer carries a note. This
catches invented figures, but not a real figure used for the wrong thing.

## Develop

```powershell
uv run pytest
uv run ruff check
```

The tests use a scripted model and made-up web replies, so they need neither Ollama nor the network.

The editor's source is in `web`, and needs [Node](https://nodejs.org). The built copy in
`src/agentflow/web` is part of the repo, so rebuild it after each change:

```powershell
cd web
npm install
npm test
npm run build
```

For a live preview, run `uv run agentflow serve --no-browser` in one window and `npm run dev` in
another, then add the `#token=...` part of the engine's address to the preview's address.
