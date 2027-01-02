"""The engine's HTTP API, and the visual editor that uses it."""

import asyncio
import contextlib
import mimetypes
import secrets
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Security
from fastapi.security import HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .blocks import BLOCKS
from .engine import Engine
from .store import Store
from .workflow import Workflow

# The built editor. Its source is in the web folder.
EDITOR = Path(__file__).parent / "web"
# On Windows, other programs can register .js as plain text, and browsers refuse to run that.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("image/svg+xml", ".svg")


class EditorFiles(StaticFiles):
    async def get_response(self, path: str, scope: Any) -> Any:
        response = await super().get_response(path, scope)
        # Only the editor's own scripts may run, and other sites may not show it in a frame.
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-cache"
        return response


class RunRequest(BaseModel):
    input: dict[str, Any] = {}


def create_app(store: Store, token: str) -> FastAPI:
    engine = Engine(store)
    bearer = HTTPBearer(auto_error=False)

    # Without this, any web page open in the user's browser could call the engine.
    async def check_token(given: Annotated[Any, Security(bearer)]) -> None:
        if given is None or not secrets.compare_digest(given.credentials.encode(), token.encode()):
            raise HTTPException(401, "Missing or wrong token")

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        watcher = asyncio.create_task(engine.watch_schedules())
        yield
        watcher.cancel()
        await engine.shut_down()
        store.close()

    app = FastAPI(title="Agentflow engine", lifespan=lifespan)
    api = APIRouter(prefix="/api", dependencies=[Depends(check_token)])

    def find(workflow_id: str) -> Workflow:
        if workflow := store.workflow(workflow_id):
            return workflow
        raise HTTPException(404, "No such workflow")

    def show(workflow_id: str, workflow: Workflow) -> dict:
        return {"id": workflow_id, **workflow.model_dump(mode="json")}

    @api.get("/blocks")
    async def list_block_types() -> list[dict]:
        return [
            {
                "type": name,
                "label": kind.label,
                "is_trigger": kind.is_trigger,
                "outputs": kind.outputs,
                "settings": kind.settings.model_json_schema(),
            }
            for name, kind in BLOCKS.items()
        ]

    @api.get("/workflows")
    async def list_workflows() -> list[dict]:
        return [
            {"id": workflow_id, "name": workflow.name, "enabled": workflow.enabled}
            for workflow_id, workflow in store.workflows().items()
        ]

    @api.post("/workflows", status_code=201)
    async def create_workflow(workflow: Workflow) -> dict:
        return show(store.save(workflow), workflow)

    @api.get("/workflows/{workflow_id}")
    async def get_workflow(workflow_id: str) -> dict:
        return show(workflow_id, find(workflow_id))

    @api.put("/workflows/{workflow_id}")
    async def update_workflow(workflow_id: str, workflow: Workflow) -> dict:
        find(workflow_id)
        return show(store.save(workflow, workflow_id), workflow)

    @api.delete("/workflows/{workflow_id}", status_code=204)
    async def delete_workflow(workflow_id: str) -> None:
        find(workflow_id)
        await engine.cancel_workflow(workflow_id)
        store.delete(workflow_id)

    @api.post("/workflows/{workflow_id}/runs", status_code=202)
    async def start_run(workflow_id: str, request: RunRequest | None = None) -> dict:
        find(workflow_id)
        return {"id": engine.start(workflow_id, "hand", request.input if request else None)}

    @api.get("/workflows/{workflow_id}/runs")
    async def list_runs(workflow_id: str) -> list[dict]:
        find(workflow_id)
        return store.runs(workflow_id)

    @api.get("/runs/{run_id}")
    async def get_run(run_id: str) -> dict:
        if run := store.run(run_id):
            return run
        raise HTTPException(404, "No such run")

    @api.post("/runs/{run_id}/cancel", status_code=204)
    async def cancel_run(run_id: str) -> None:
        if not await engine.cancel(run_id):
            raise HTTPException(409, "This run is not in progress")

    app.include_router(api)
    app.mount("/", EditorFiles(directory=EDITOR, html=True))
    return app
