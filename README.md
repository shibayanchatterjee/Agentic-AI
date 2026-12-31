# Agentic-AI

Agentic AI development.

## Stock research agent

Ask questions about a company's stock and get answers taken from its filings with the US Securities
and Exchange Commission (SEC). It runs on your own computer with [Ollama](https://ollama.com), and
is built with [Pydantic AI](https://pydantic.dev/docs/ai/).

It covers companies that file with the SEC. It has no share prices or news yet, and it does not
give investment advice. Check important figures against the filings it links to.

### Set up (Windows, in PowerShell)

1. Install [Ollama](https://ollama.com/download) and [uv](https://docs.astral.sh/uv/), then get a
   model:

   ```powershell
   ollama pull qwen3.5:4b
   ```

   This model is about 3.3 GB. If your computer has memory to spare, `qwen3.5:9b` (about 6.6 GB)
   may give better answers. Set `STOCK_AGENT_MODEL` to match in the next step.

2. In this folder, copy the settings file, open it, and put in your name and email. The SEC requires
   them from automated tools.

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

3. In Ollama's settings, raise the context length to at least 16k. With less than 24 GB of video
   memory, Ollama defaults to 4k. That is too small to hold the filing passages, so the model would
   lose part of what it read.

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

### Develop

```powershell
uv run pytest
uv run ruff check
```

The tests use a scripted model and made-up SEC data, so they need neither Ollama nor the network.
