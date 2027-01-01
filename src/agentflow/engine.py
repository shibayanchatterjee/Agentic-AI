"""Starts runs, by hand or on a schedule, and keeps track of the ones in progress."""

import asyncio
import logging
from datetime import datetime
from typing import Any

from .blocks import ScheduleTrigger
from .runner import run_workflow
from .store import Store

log = logging.getLogger("agentflow")


class Engine:
    def __init__(self, store: Store):
        self.store = store
        self._tasks: dict[str, tuple[str, asyncio.Task]] = {}
        self._checked = datetime.now()

    def start(self, workflow_id: str, started_by: str, data: dict[str, Any] | None = None) -> str:
        """Start a run in the background and return its id."""
        workflow = self.store.workflow(workflow_id)
        run_id = self.store.start_run(workflow_id, started_by)

        async def work() -> None:
            status = "failed"
            try:
                status = await run_workflow(
                    workflow, data, lambda step: self.store.record(run_id, step)
                )
            except asyncio.CancelledError:
                status = "cancelled"
            finally:
                self.store.finish_run(run_id, status)
                self._tasks.pop(run_id, None)

        self._tasks[run_id] = (workflow_id, asyncio.create_task(work()))
        return run_id

    def is_running(self, workflow_id: str) -> bool:
        return any(workflow_id == running for running, _ in self._tasks.values())

    async def cancel(self, run_id: str) -> bool:
        if run_id not in self._tasks:
            return False
        await self._stop([self._tasks[run_id][1]])
        return True

    async def cancel_workflow(self, workflow_id: str) -> None:
        await self._stop([task for owner, task in self._tasks.values() if owner == workflow_id])

    async def shut_down(self) -> None:
        await self._stop([task for _, task in self._tasks.values()])

    async def _stop(self, tasks: list[asyncio.Task]) -> None:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def start_due(self, now: datetime) -> None:
        """Start every enabled workflow whose time came since the last check.

        Times that passed while the engine was off are not caught up.
        """
        since, self._checked = self._checked, now
        for workflow_id, workflow in self.store.workflows().items():
            if not workflow.enabled or workflow.trigger.type != "schedule_trigger":
                continue
            schedule = ScheduleTrigger.model_validate(workflow.trigger.settings)
            if schedule.next_after(since) > now:
                continue
            if self.is_running(workflow_id):
                log.warning("Skipped %s, because its last run has not finished", workflow.name)
                continue
            log.info("Starting %s on schedule", workflow.name)
            self.start(workflow_id, "schedule")

    async def watch_schedules(self, every: float = 5) -> None:
        while True:
            try:
                self.start_due(datetime.now())
            except Exception:
                log.exception("Could not check the schedules")
            await asyncio.sleep(every)
