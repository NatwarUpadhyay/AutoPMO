"""AutoPMO API - runnable MVP.

Run it:  python -m uvicorn api.main:app --port 8000
Tests:   pytest
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, field_validator

from . import engine, report
from .store import create_store

VERSION = "0.2.0"


def _check_start_date(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("start_date must be an ISO date like 2026-01-05") from exc
    return value


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200, description="Project name")
    target_env: str | None = Field("azure", description="aws, azure, gcp, or openshift")
    description: str | None = Field(None, description="Brief project description")
    timeline_weeks: int = Field(12, ge=1, le=104)
    team_size: int = Field(4, ge=1, le=100)
    complexity: str = Field("medium", pattern="^(low|medium|high)$")
    team_experience_years: float = Field(3.0, ge=0, le=40)
    budget: float | None = Field(None, ge=0)
    regulated: bool = False
    start_date: str | None = Field(None, description="Optional ISO start date, e.g. 2026-01-05")

    @field_validator("start_date")
    @classmethod
    def _validate_start_date(cls, value: str | None) -> str | None:
        return _check_start_date(value)


class ProjectUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    target_env: str | None = None
    description: str | None = None
    timeline_weeks: int | None = Field(None, ge=1, le=104)
    team_size: int | None = Field(None, ge=1, le=100)
    complexity: str | None = Field(None, pattern="^(low|medium|high)$")
    team_experience_years: float | None = Field(None, ge=0, le=40)
    budget: float | None = Field(None, ge=0)
    regulated: bool | None = None
    start_date: str | None = None

    @field_validator("start_date")
    @classmethod
    def _validate_start_date(cls, value: str | None) -> str | None:
        return _check_start_date(value)


class Project(ProjectCreate):
    id: str
    wbs: dict[str, Any] = Field(default_factory=dict)
    risk_assessment: dict[str, Any] = Field(default_factory=dict)


class AgentTask(BaseModel):
    agent: str = Field(..., description="planning or risk")
    payload: dict[str, Any] = Field(default_factory=dict)


def _build_plan_and_risk(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    wbs = engine.build_wbs(
        data["name"],
        data.get("target_env") or "azure",
        data["timeline_weeks"],
        data["team_size"],
        data.get("start_date"),
    )
    risk = engine.assess_risk(
        data.get("complexity") or "medium",
        data["team_experience_years"],
        data["timeline_weeks"],
        data.get("budget"),
        bool(data.get("regulated", False)),
    )
    return wbs, risk


def create_app(store: Any = None) -> FastAPI:
    app = FastAPI(
        title="AutoPMO API",
        version=VERSION,
        description="Deterministic project planning and delivery-risk API for cloud migrations.",
    )
    app.state.store = store if store is not None else create_store()

    def _store():
        return app.state.store

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "autopmo-api",
            "version": VERSION,
            "storage": _store().kind,
        }

    @app.post("/api/v1/projects", response_model=Project, status_code=201)
    def create_project(payload: ProjectCreate) -> Project:
        project_id = str(uuid4())
        data = payload.model_dump()
        wbs, risk = _build_plan_and_risk(data)
        project = Project(id=project_id, **data, wbs=wbs, risk_assessment=risk)
        _store().put(project_id, project.model_dump())
        return project

    @app.get("/api/v1/projects", response_model=list[Project])
    def list_projects() -> list[Project]:
        return [Project(**item) for item in _store().list()]

    @app.get("/api/v1/projects/summary")
    def projects_summary() -> dict[str, Any]:
        items = _store().list()
        bands = {"low": 0, "medium": 0, "high": 0, "critical": 0}
        envs: dict[str, int] = {}
        total_effort = 0
        risk_scores: list[float] = []
        for item in items:
            assessment = item.get("risk_assessment") or {}
            band = assessment.get("band", "low")
            bands[band] = bands.get(band, 0) + 1
            env = item.get("target_env") or "azure"
            envs[env] = envs.get(env, 0) + 1
            total_effort += int((item.get("wbs") or {}).get("total_effort_hours", 0))
            if "score" in assessment:
                risk_scores.append(float(assessment["score"]))
        return {
            "projects": len(items),
            "by_band": bands,
            "by_env": envs,
            "total_effort_hours": total_effort,
            "average_risk_score": round(sum(risk_scores) / len(risk_scores), 3)
            if risk_scores else 0.0,
        }

    @app.get("/api/v1/projects/{project_id}", response_model=Project)
    def get_project(project_id: str) -> Project:
        item = _store().get(project_id)
        if not item:
            raise HTTPException(status_code=404, detail="Project not found")
        return Project(**item)

    @app.patch("/api/v1/projects/{project_id}", response_model=Project)
    def update_project(project_id: str, payload: ProjectUpdate) -> Project:
        item = _store().get(project_id)
        if not item:
            raise HTTPException(status_code=404, detail="Project not found")
        changes = payload.model_dump(exclude_unset=True)
        merged = {**item, **changes}
        wbs, risk = _build_plan_and_risk(merged)
        merged["wbs"] = wbs
        merged["risk_assessment"] = risk
        project = Project(**merged)
        _store().put(project_id, project.model_dump())
        return project

    @app.delete("/api/v1/projects/{project_id}", status_code=204)
    def delete_project(project_id: str) -> None:
        if not _store().delete(project_id):
            raise HTTPException(status_code=404, detail="Project not found")

    @app.post("/api/v1/projects/{project_id}/plan")
    def project_plan(project_id: str) -> dict[str, Any]:
        item = _store().get(project_id)
        if not item:
            raise HTTPException(status_code=404, detail="Project not found")
        wbs = engine.build_wbs(
            item["name"],
            item.get("target_env") or "azure",
            item["timeline_weeks"],
            item["team_size"],
            item.get("start_date"),
        )
        item["wbs"] = wbs
        _store().put(project_id, item)
        return {"project_id": project_id, "wbs": wbs}

    @app.post("/api/v1/projects/{project_id}/risk")
    def project_risk(project_id: str) -> dict[str, Any]:
        item = _store().get(project_id)
        if not item:
            raise HTTPException(status_code=404, detail="Project not found")
        return {
            "project_id": project_id,
            "risk_assessment": item["risk_assessment"],
            "risk_register": engine.risk_register(item),
        }

    @app.get("/api/v1/projects/{project_id}/plan/export", response_class=PlainTextResponse)
    def export_plan(
        project_id: str,
        format: str = Query("markdown", pattern="^(markdown|md|csv)$"),
    ) -> PlainTextResponse:
        item = _store().get(project_id)
        if not item:
            raise HTTPException(status_code=404, detail="Project not found")
        if not item.get("wbs"):
            item["wbs"] = engine.build_wbs(
                item["name"],
                item.get("target_env") or "azure",
                item["timeline_weeks"],
                item["team_size"],
                item.get("start_date"),
            )
            _store().put(project_id, item)
        if format == "csv":
            return PlainTextResponse(report.wbs_csv(item), media_type="text/csv")
        return PlainTextResponse(report.wbs_markdown(item), media_type="text/markdown")

    @app.get("/api/v1/projects/{project_id}/risk/export", response_class=PlainTextResponse)
    def export_risk(project_id: str) -> PlainTextResponse:
        item = _store().get(project_id)
        if not item:
            raise HTTPException(status_code=404, detail="Project not found")
        register = engine.risk_register(item)
        return PlainTextResponse(
            report.risk_markdown(item, register), media_type="text/markdown"
        )

    @app.post("/api/v1/agents/execute")
    def execute_agent(task: AgentTask) -> dict[str, Any]:
        name = task.agent.lower()
        if name == "planning":
            wbs = engine.build_wbs(
                str(task.payload.get("name", "Untitled migration")),
                str(task.payload.get("target_env", "azure")),
                int(task.payload.get("timeline_weeks", 12)),
                int(task.payload.get("team_size", 4)),
                task.payload.get("start_date"),
            )
            return {"agent": "planning", "result": {"wbs": wbs}}
        if name == "risk":
            return {"agent": "risk", "result": {
                "risk": engine.assess_risk(
                    str(task.payload.get("complexity", "medium")),
                    float(task.payload.get("team_experience_years", 3.0)),
                    int(task.payload.get("timeline_weeks", 12)),
                    task.payload.get("budget"),
                    bool(task.payload.get("regulated", False)),
                )
            }}
        raise HTTPException(status_code=400, detail=f"Unknown agent: {task.agent}")

    @app.get("/api/v1/models/predict")
    def model_predict(
        model: str = Query(..., description="risk_predictor is the supported model"),
        complexity: str = Query("medium"),
        team_experience_years: float = Query(3.0, ge=0, le=40),
        timeline_weeks: int = Query(12, ge=1, le=104),
        budget: float | None = Query(None, ge=0),
        regulated: bool = Query(False),
    ) -> dict[str, Any]:
        if model != "risk_predictor":
            raise HTTPException(status_code=400, detail=f"Unknown model: {model}")
        result = engine.assess_risk(
            complexity, team_experience_years, timeline_weeks, budget, regulated
        )
        return {"model": model, "prediction": result}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api.main:app", host="0.0.0.0", port=8000)
