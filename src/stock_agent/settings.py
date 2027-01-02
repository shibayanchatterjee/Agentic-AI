"""Settings from the environment, shared by the command line and by workflow blocks."""

import os

from pydantic_ai.exceptions import (
    AgentRunError,
    ModelAPIError,
    ModelNotFoundError,
    ModelRequestRejectedError,
)
from pydantic_ai.models.ollama import OllamaModel
from pydantic_ai.providers.ollama import OllamaProvider

DEFAULT_MODEL = "qwen3.5:4b"
DEFAULT_BASE_URL = "http://localhost:11434/v1"


def sec_contact() -> str | None:
    """The name and email to give the SEC, or None if they are not set up."""
    contact = os.environ.get("SEC_USER_AGENT", "").strip()
    return contact if "@" in contact and not contact.endswith("@example.com") else None


def model_name(name: str | None = None) -> str:
    return name or os.environ.get("STOCK_AGENT_MODEL") or DEFAULT_MODEL


def base_url() -> str:
    return os.environ.get("OLLAMA_BASE_URL") or DEFAULT_BASE_URL


def ollama_model(name: str | None = None) -> OllamaModel:
    return OllamaModel(model_name(name), provider=OllamaProvider(base_url=base_url()))


def explain(error: AgentRunError, model: str) -> str:
    if isinstance(error, ModelNotFoundError):
        return f"Ollama does not have the model {model}. Get it with: ollama pull {model}"
    if isinstance(error, ModelAPIError) and not isinstance(error, ModelRequestRejectedError):
        return f"Could not reach Ollama at {base_url()}. Is it running?"
    return f"The model could not finish: {error}"
