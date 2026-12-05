"""HTTP endpoints. All state changes go through the RunManager."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body, HTTPException, Request, Response
from fastapi.responses import FileResponse, PlainTextResponse

from crawlerama.api.assistant import ToolFailure
from crawlerama.api.schemas import (
    BulkDecision,
    CreateRunRequest,
    ExecuteRequest,
    ScenarioPatch,
    run_summary,
    run_view,
)
from crawlerama.automation.runner import html_report_file
from crawlerama.models import Run
from crawlerama.services.pipeline import RunManager

router = APIRouter(prefix="/api")


def _manager(request: Request) -> RunManager:
    return request.app.state.manager


def _view(request: Request, run: Run) -> dict[str, Any]:
    return run_view(run, needs_credentials=_manager(request).needs_credentials(run))


@router.get("/config")
async def get_config(request: Request) -> dict[str, Any]:
    settings = request.app.state.settings
    return {
        "model": settings.model,
        "driver": settings.driver,
        "default_max_pages": settings.default_max_pages,
        "max_pages_limit": settings.max_pages_limit,
    }


@router.get("/runs")
async def list_runs(request: Request) -> list[dict[str, Any]]:
    return [run_summary(run) for run in _manager(request).list_runs()]


@router.post("/runs", status_code=201)
async def create_run(body: CreateRunRequest, request: Request) -> dict[str, Any]:
    limit = request.app.state.settings.max_pages_limit
    if body.max_pages > limit:
        raise HTTPException(422, f"The page limit cannot exceed {limit}.")
    run = await _manager(request).create(
        url=body.url,
        project=body.project,
        credentials=body.credentials(),
        max_pages=body.max_pages,
        show_browser=body.show_browser,
    )
    return _view(request, run)


@router.get("/runs/{run_id}")
async def get_run(run_id: str, request: Request) -> dict[str, Any]:
    return _view(request, _manager(request).get(run_id))


@router.delete("/runs/{run_id}", status_code=204)
async def delete_run(run_id: str, request: Request) -> Response:
    await _manager(request).delete(run_id)
    return Response(status_code=204)


@router.patch("/runs/{run_id}/scenarios/{scenario_id}")
async def update_scenario(
    run_id: str, scenario_id: str, body: ScenarioPatch, request: Request
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    return _view(request, _manager(request).update_scenario(run_id, scenario_id, changes))


@router.post("/runs/{run_id}/scenarios/decide-pending")
async def decide_pending(run_id: str, body: BulkDecision, request: Request) -> dict[str, Any]:
    return _view(request, _manager(request).decide_pending(run_id, body.status))


@router.post("/runs/{run_id}/generate", status_code=202)
async def generate_scripts(run_id: str, request: Request) -> dict[str, Any]:
    return _view(request, _manager(request).generate(run_id))


@router.post("/runs/{run_id}/execute", status_code=202)
async def execute_scripts(run_id: str, body: ExecuteRequest, request: Request) -> dict[str, Any]:
    run = _manager(request).execute(run_id, headed=body.headed, credentials=body.credentials())
    return _view(request, run)


@router.post("/assistant/{tool}")
async def call_assistant_tool(
    tool: str, request: Request, args: Annotated[dict[str, Any], Body()]
) -> dict[str, Any]:
    """Entry point for the MCP server: run one tool on behalf of a chat assistant."""
    try:
        return {"text": await request.app.state.assistant.call(tool, args), "is_error": False}
    except ToolFailure as failure:
        return {"text": str(failure), "is_error": True}


@router.get("/runs/{run_id}/files/{path:path}", response_class=PlainTextResponse)
async def read_generated_file(run_id: str, path: str, request: Request) -> str:
    manager = _manager(request)
    # Only files the generator listed can be read, which also rules out path tricks.
    if path not in manager.get(run_id).generated_files:
        raise HTTPException(404, "No such generated file.")
    return (manager.suite_dir / path).read_text(encoding="utf-8")


@router.get("/runs/{run_id}/report")
async def get_report(run_id: str, request: Request) -> FileResponse:
    manager = _manager(request)
    report = manager.suite_dir / html_report_file(manager.get(run_id).project)
    if not report.is_file():
        raise HTTPException(404, "No report yet. Run the tests first.")
    # The report embeds output from the application under test. The sandbox gives it its own
    # origin so nothing in it can act on this API.
    return FileResponse(
        report,
        media_type="text/html",
        headers={"Content-Security-Policy": "sandbox allow-scripts"},
    )
