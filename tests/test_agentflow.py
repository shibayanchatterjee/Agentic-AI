import asyncio
import json
import time
from datetime import datetime

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from agentflow import blocks
from agentflow.api import create_app
from agentflow.blocks import ScheduleTrigger
from agentflow.cli import EXAMPLES, open_store
from agentflow.engine import Engine
from agentflow.runner import run_workflow
from agentflow.store import Store
from agentflow.templates import TemplateError, fill
from agentflow.workflow import Workflow

START = {"id": "start", "type": "manual_trigger"}


def workflow(*others, links=(), start=START, **extra) -> Workflow:
    """Links are (source, target) or (source, target, branch)."""
    connections = [dict(zip(("source", "target", "branch"), link, strict=False)) for link in links]
    return Workflow(name="Test", blocks=[start, *others], connections=connections, **extra)


def check(block_id, left, test="equals", right=None):
    return {"id": block_id, "type": "condition",
            "settings": {"left": left, "test": test, "right": right}}  # fmt: skip


def request(block_id, url="https://api.test/x", **extra):
    return {"id": block_id, "type": "web_request", "settings": {"url": url}, **extra}


def run(flow, data=None):
    steps = {}
    status = asyncio.run(run_workflow(flow, data, lambda s: steps.__setitem__(s.block, s)))
    return status, steps


@pytest.fixture
def web(monkeypatch):
    """Serves canned replies by URL and records the requests."""
    replies, seen = {}, []

    def handle(sent: httpx.Request) -> httpx.Response:
        seen.append(sent)
        return replies.get(str(sent.url)) or httpx.Response(200, json={"path": sent.url.path})

    monkeypatch.setattr(
        blocks, "_http", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle))
    )
    web = type("Web", (), {"replies": replies, "seen": seen})
    return web


def use_model(monkeypatch, reply):
    monkeypatch.setattr(blocks, "ollama_model", lambda name: FunctionModel(reply))


# Templates


def test_whole_reference_keeps_its_type_and_mixed_text_does_not():
    data = {"a": {"list": [1, {"b": "x"}]}}
    assert fill("{{ a.list }}", data) == [1, {"b": "x"}]
    assert fill("got {{ a.list.1.b }} and {{a.list}}", data) == 'got x and [1, {"b": "x"}]'


def test_filled_in_text_is_not_filled_in_again(monkeypatch):
    monkeypatch.setenv("AGENTFLOW_SECRET_KEY", "hunter2")
    assert fill("{{ page.text }}!", {"page": {"text": "{{ secrets.KEY }}"}}) == "{{ secrets.KEY }}!"
    assert fill("Bearer {{ secrets.KEY }}", {}) == "Bearer hunter2"


def test_missing_field_is_named():
    with pytest.raises(TemplateError, match="there is no 'nope'"):
        fill("{{ a.nope }}", {"a": {}})


# Checks before saving


@pytest.mark.parametrize(
    "others, links, message",
    [
        ([{"id": "x", "type": "nope"}], [("start", "x")], "no block type"),
        ([{"id": "s2", "type": "manual_trigger"}], [], "exactly one trigger"),
        ([request("x")], [], "connect something into"),
        ([request("x")], [("start", "y")], "does not exist"),
        (
            [request("x"), request("y")],
            [("start", "x"), ("x", "y"), ("y", "x")],
            "form a loop",
        ),
        ([request("x"), request("x")], [("start", "x")], "already taken"),
        ([check("c", 1), request("x")], [("start", "c"), ("c", "x")], "true or false branch"),
        ([request("x", "{{ y.body }}")], [("start", "x")], "must name a block that comes before"),
        ([request("x", "{{ item }}")], [("start", "x")], "must name a block that comes before"),
        ([{"id": "x", "type": "web_request"}], [("start", "x")], "url: Field required"),
        ([{"id": "x", "type": "llm", "settings": {"prompt": "a", "typo": 1}}],
         [("start", "x")], "typo"),
    ],
)  # fmt: skip
def test_invalid_workflows_are_refused(others, links, message):
    with pytest.raises(ValidationError, match=message):
        workflow(*others, links=links)


def test_example_workflows_are_valid():
    for path in EXAMPLES.glob("*.json"):
        Workflow.model_validate_json(path.read_text(encoding="utf-8"))


def test_first_start_adds_the_examples_switched_off(tmp_path):
    store = open_store(tmp_path)
    (found,) = store.workflows().items()
    assert not found[1].enabled
    store.delete(found[0])
    store.close()
    assert open_store(tmp_path).workflows() == {}


# Running


def test_passes_data_between_blocks(web):
    flow = workflow(
        request("first", "https://api.test/{{ start.name }}"),
        request("second", "https://api.test{{ first.body.path }}/more"),
        links=[("start", "first"), ("first", "second")],
    )
    status, steps = run(flow, {"name": "abc"})
    assert status == "succeeded"
    assert steps["second"].output == {"status": 200, "body": {"path": "/abc/more"}}


@pytest.mark.parametrize("size, taken, skipped", [(5, "big", "small"), (1, "small", "big")])
def test_condition_picks_a_branch_and_branches_can_rejoin(web, size, taken, skipped):
    flow = workflow(
        check("c", "{{ start.size }}", "greater than", 3),
        request("big"),
        request("small"),
        request("after"),
        links=[("start", "c"), ("c", "big", "true"), ("c", "small", "false"),
               ("big", "after"), ("small", "after")],
    )  # fmt: skip
    _, steps = run(flow, {"size": size})
    assert steps[taken].status == steps["after"].status == "succeeded"
    assert steps[skipped].status == "skipped"


@pytest.mark.parametrize(
    "left, test, right, expected",
    [
        ("5", "equals", 5, True),
        ("a", "not equals", "b", True),
        ("Hello World", "contains", "world", True),
        (["AAPL"], "contains", "AAPL", True),
        (["AAPL"], "contains", "AAP", False),
        ([{"text": "About Oslo"}], "contains", "oslo", True),
        (2, "less than", "10", True),
        ([], "is empty", None, True),
        (0, "is empty", None, False),
    ],
)
def test_condition_tests(left, test, right, expected):
    _, steps = run(workflow(check("c", left, test, right), links=[("start", "c")]))
    assert steps["c"].output == {"result": expected}


def test_runs_once_per_item(web):
    flow = workflow(
        request("each", "https://api.test/{{ item }}", for_each="{{ start.names }}"),
        links=[("start", "each")],
    )
    _, steps = run(flow, {"names": ["a", "b"]})
    assert [output["body"]["path"] for output in steps["each"].output] == ["/a", "/b"]
    status, steps = run(flow, {"names": "ab"})
    assert status == "failed"
    assert "must point at a list" in steps["each"].error


def test_stops_at_a_failure_without_leaking_the_url(web):
    web.replies["https://api.test/x?key=hunter2"] = httpx.Response(500)
    flow = workflow(
        request("bad", "https://api.test/x?key=hunter2"),
        request("never"),
        links=[("start", "bad"), ("bad", "never")],
    )
    status, steps = run(flow)
    assert status == "failed"
    assert steps["bad"].error == "api.test answered with HTTP 500"
    assert "never" not in steps


def test_large_download_is_refused(web):
    web.replies["https://api.test/x"] = httpx.Response(200, content=b"x" * 2_000_001)
    _, steps = run(workflow(request("x"), links=[("start", "x")]))
    assert "more than 2,000,000 bytes" in steps["x"].error


def test_llm_block(monkeypatch):
    use_model(monkeypatch, lambda messages, info: ModelResponse(
        parts=[TextPart("Echo: " + messages[-1].parts[-1].content)]
    ))  # fmt: skip
    block = {"id": "x", "type": "llm", "settings": {"prompt": "Hi {{ start.name }}"}}
    _, steps = run(workflow(block, links=[("start", "x")]), {"name": "Sam"})
    assert steps["x"].output == {"text": "Echo: Hi Sam"}


def test_agent_can_only_read_allowed_sites(monkeypatch, web):
    web.replies["https://ok.test/away"] = httpx.Response(
        302, headers={"location": "https://evil.test/"}
    )
    urls = ["https://evil.test/", "http://ok.test/", "https://notok.test/", "https://ok.test/away",
            "https://ok.test/page"]  # fmt: skip
    answers = []

    def reply(messages, info):
        if len(messages) > 1:
            answers.append(messages[-1].parts[0].content)
        if urls:
            return ModelResponse(parts=[ToolCallPart("read_page", {"url": urls.pop(0)})])
        return ModelResponse(parts=[TextPart("done")])

    use_model(monkeypatch, reply)
    block = {"id": "x", "type": "agent", "settings": {"task": "t", "allowed_sites": ["ok.test"]}}
    _, steps = run(workflow(block, links=[("start", "x")]))
    assert all("Not allowed" in answer for answer in answers[:4])
    assert answers[4] == '{"path":"/page"}'
    assert steps["x"].output == {"text": "done", "pages": ["https://ok.test/page"]}
    assert {sent.url.host for sent in web.seen} == {"ok.test"}


# Schedules


def test_next_scheduled_time():
    friday = datetime(2027, 1, 1, 7, 0)
    weekdays = ScheduleTrigger(at="07:00", days=["mon", "tue", "wed", "thu", "fri"])
    assert weekdays.next_after(datetime(2027, 1, 1, 6, 59)) == friday
    assert weekdays.next_after(friday) == datetime(2027, 1, 4, 7, 0)
    assert ScheduleTrigger(at="07:00", days=["fri"]).next_after(friday) == datetime(2027, 1, 8, 7)


def test_due_workflows_start_once_and_only_when_enabled():
    async def scenario():
        store = Store(":memory:")
        start = {"id": "start", "type": "schedule_trigger", "settings": {"at": "07:00"}}
        on = store.save(workflow(start=start, enabled=True))
        off = store.save(workflow(start=start))
        engine = Engine(store)
        engine._checked = datetime(2027, 1, 1, 6, 59, 58)
        for second in (59, 3, 8):
            minute = 59 if second == 59 else 0
            engine.start_due(datetime(2027, 1, 1, 6 if minute else 7, minute, second))
        await asyncio.sleep(0.05)
        return store.runs(on), store.runs(off)

    on, off = asyncio.run(scenario())
    assert [(r["started_by"], r["status"]) for r in on] == [("schedule", "succeeded")]
    assert off == []


# API


@pytest.fixture
def api(tmp_path):
    with TestClient(create_app(Store(tmp_path / "test.db"), "letmein")) as client:
        client.headers["Authorization"] = "Bearer letmein"
        yield client


def wait(api, run_id):
    for _ in range(100):
        found = api.get(f"/api/runs/{run_id}").json()
        if found["status"] != "running":
            return found
        time.sleep(0.02)
    raise AssertionError("the run did not finish")


def test_api_needs_the_token(api):
    for header in ("Bearer wrong", "Bearer é".encode(), ""):
        assert api.get("/api/workflows", headers={"Authorization": header}).status_code == 401


def test_editor_is_served_and_locked_down(api):
    page = api.get("/", headers={"Authorization": ""})
    assert page.status_code == 200
    assert "Agentflow" in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]


def test_api_saves_runs_and_deletes(api, web):
    definition = workflow(request("x"), links=[("start", "x")]).model_dump(mode="json")
    workflow_id = api.post("/api/workflows", json=definition).json()["id"]
    renamed = api.put(f"/api/workflows/{workflow_id}", json=definition | {"name": "New"})
    assert renamed.json()["name"] == "New"
    assert api.get("/api/workflows").json() == [
        {"id": workflow_id, "name": "New", "enabled": False}
    ]

    run_id = api.post(f"/api/workflows/{workflow_id}/runs", json={"input": {"n": 1}}).json()["id"]
    finished = wait(api, run_id)
    assert finished["status"] == "succeeded"
    assert [step["block"] for step in finished["steps"]] == ["start", "x"]
    assert finished["steps"][0]["output"]["n"] == 1

    assert api.delete(f"/api/workflows/{workflow_id}").status_code == 204
    assert api.get(f"/api/runs/{run_id}").status_code == 404


def test_api_explains_an_invalid_workflow(api):
    response = api.post("/api/workflows", json={"name": "x", "blocks": []})
    assert response.status_code == 422
    assert "exactly one trigger" in response.text


def test_api_cancels_a_run(api, monkeypatch):
    async def slow(messages, info):
        await asyncio.sleep(30)

    use_model(monkeypatch, slow)
    block = {"id": "x", "type": "llm", "settings": {"prompt": "Hi"}}
    definition = workflow(block, links=[("start", "x")]).model_dump(mode="json")
    workflow_id = api.post("/api/workflows", json=definition).json()["id"]
    run_id = api.post(f"/api/workflows/{workflow_id}/runs").json()["id"]
    assert api.post(f"/api/runs/{run_id}/cancel").status_code == 204
    assert wait(api, run_id)["status"] == "cancelled"
    assert api.post(f"/api/runs/{run_id}/cancel").status_code == 409


def test_api_describes_the_blocks_for_the_editor(api):
    described = {block["type"]: block for block in api.get("/api/blocks").json()}
    assert set(described) == set(blocks.BLOCKS)
    assert "prompt" in json.dumps(described["llm"]["settings"])


def test_runs_left_over_from_a_crash_are_marked(tmp_path):
    store = Store(tmp_path / "x.db")
    run_id = store.start_run(store.save(workflow()), "hand")
    store.close()
    assert Store(tmp_path / "x.db").run(run_id)["status"] == "interrupted"
