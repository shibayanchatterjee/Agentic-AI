"""Runs a workflow, one block at a time."""

import asyncio
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from .blocks import BLOCKS, BlockError
from .templates import TemplateError, fill
from .workflow import Block, Workflow

BLOCK_TIMEOUT = 30 * 60
MAX_ITEMS = 100

Status = Literal["running", "succeeded", "failed", "skipped", "cancelled"]


class Step(BaseModel):
    """What happened to one block during a run."""

    block: str
    status: Status
    output: Any = None
    error: str | None = None


async def _run_once(block: Block, data: dict[str, Any]) -> Any:
    kind = BLOCKS[block.type]
    try:
        settings = kind.settings.model_validate(fill(block.settings, data))
    except ValidationError as error:
        problem = error.errors()[0]
        where = ".".join(map(str, problem["loc"]))
        raise BlockError(f"{where}: {problem['msg']}") from error
    return await kind.run(settings)


async def _run_block(block: Block, data: dict[str, Any]) -> Any:
    if block.for_each is None:
        return await _run_once(block, data)
    items = fill(block.for_each, data)
    if not isinstance(items, list):
        raise BlockError("The 'for each' setting must point at a list")
    if len(items) > MAX_ITEMS:
        raise BlockError(f"The list has {len(items)} items, and the limit is {MAX_ITEMS}")
    # One at a time, because a local model can usually only answer one request well at once.
    return [await _run_once(block, data | {"item": item}) for item in items]


async def run_workflow(
    workflow: Workflow,
    trigger_input: dict[str, Any] | None = None,
    on_step: Callable[[Step], None] = lambda step: None,
) -> Status:
    """Run every block that the connections lead to, and report each change through `on_step`.

    A block runs if at least one connection into it was followed. The run stops at the first
    block that fails.
    """
    data: dict[str, Any] = {}
    followed: set[int] = set()
    for block in workflow.order():
        incoming = [i for i, c in enumerate(workflow.connections) if c.target == block.id]
        if incoming and not followed.intersection(incoming):
            on_step(Step(block=block.id, status="skipped"))
            continue
        on_step(Step(block=block.id, status="running"))
        try:
            if not incoming and trigger_input:
                merged = {**block.settings.get("input", {}), **trigger_input}
                settings = {**block.settings, "input": merged}
                block = block.model_copy(update={"settings": settings})
            async with asyncio.timeout(BLOCK_TIMEOUT):
                output = await _run_block(block, data)
        except asyncio.CancelledError:
            on_step(Step(block=block.id, status="cancelled"))
            raise
        except Exception as error:
            if isinstance(error, TimeoutError):
                message = f"Stopped after {BLOCK_TIMEOUT // 60} minutes"
            elif isinstance(error, (BlockError, TemplateError)):
                message = str(error)
            else:
                message = f"Unexpected {type(error).__name__}: {error}"
            on_step(Step(block=block.id, status="failed", error=message))
            return "failed"
        data[block.id] = output
        on_step(Step(block=block.id, status="succeeded", output=output))
        for i, connection in enumerate(workflow.connections):
            if connection.source == block.id and (
                connection.branch is None or (connection.branch == "true") == output["result"]
            ):
                followed.add(i)
    return "succeeded"
