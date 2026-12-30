import csv
import io

import pytest
from fastapi.testclient import TestClient

from api import engine, report
from api.main import create_app
from api.store import MemoryStore


def make_client():
    return TestClient(create_app(MemoryStore()))


LOW_RISK = {"name": "Low risk move", "complexity": "low", "team_experience_years": 10,
            "timeline_weeks": 24, "budget": 200000, "regulated": False}
HIGH_RISK = {"name": "High risk move", "complexity": "high", "team_experience_years": 0,
             "timeline_weeks": 4, "budget": 0, "regulated": True}


# ---- PA04 task owners ------------------------------------------------------


def test_task_owners_spread_across_team_slots():
    wbs = engine.build_wbs("Move", "azure", 12, 4)
    owners = {task["id"]: task["owner"] for phase in wbs["phases"] for task in phase["tasks"]}
    assert owners["1.1"] == "team_member_2 (platform_engineer)"
    assert owners["1.3"] == "team_member_4 (security_lead)"
    assert owners["2.2"] == "team_member_1 (delivery_lead)"
    assert owners["3.2"] == "team_member_2 (migration_engineer)"
    assert owners["3.3"] == "team_member_3 (data_engineer)"
    assert owners["4.2"] == "team_member_1 (performance_engineer)"
    solo = engine.build_wbs("Solo", "azure", 4, 1)
    assert all(
        task["owner"].startswith("team_member_1 (")
        for phase in solo["phases"] for task in phase["tasks"]
    )
    assert all(
        task["owner"].startswith(("team_member_1 (", "team_member_2 ("))
        for phase in engine.build_wbs("Pair", "azure", 4, 2)["phases"]
        for task in phase["tasks"]
    )


# ---- PA06 critical path ----------------------------------------------------


def test_critical_path_picks_largest_task_per_phase():
    wbs = engine.build_wbs("Move", "azure", 12, 4)
    path = wbs["critical_path"]
    assert [row["id"] for row in path["tasks"]] == ["1.1", "2.1", "3.2", "4.1"]
    assert [row["phase"] for row in path["tasks"]] == [
        "Assessment", "Planning", "Execution", "Validation"
    ]
    assert path["total_effort_hours"] == sum(row["effort_hours"] for row in path["tasks"])
    assert path["total_effort_hours"] == 234
    assert path["duration_weeks"] == 12
    assert path["tasks"][0]["owner"].startswith("team_member_")


# ---- PA05 phase dates ------------------------------------------------------


def test_phase_dates_follow_start_date():
    wbs = engine.build_wbs("Move", "azure", 12, 4, "2026-01-05")
    phases = wbs["phases"]
    assert wbs["start_date"] == "2026-01-05"
    assert [(p["start_date"], p["end_date"]) for p in phases] == [
        ("2026-01-05", "2026-01-18"),
        ("2026-01-19", "2026-02-01"),
        ("2026-02-02", "2026-03-08"),
        ("2026-03-09", "2026-03-22"),
    ]
    plain = engine.build_wbs("Move", "azure", 12, 4)
    assert "start_date" not in plain["phases"][0]
    with pytest.raises(ValueError, match="ISO date"):
        engine.build_wbs("Move", "azure", 12, 4, "next monday")


def test_api_validates_start_date():
    client = make_client()
    created = client.post("/api/v1/projects", json={"name": "Dated", "start_date": "2026-01-05"})
    assert created.status_code == 201
    assert created.json()["wbs"]["phases"][0]["start_date"] == "2026-01-05"
    bad = client.post("/api/v1/projects", json={"name": "Bad", "start_date": "2026-02-30"})
    assert bad.status_code == 422


# ---- PA01 update project ---------------------------------------------------


def test_patch_project_recomputes_plan_and_risk():
    client = make_client()
    created = client.post(
        "/api/v1/projects", json={"name": "ERP move", "timeline_weeks": 6, "team_size": 4}
    ).json()
    pid = created["id"]
    patched = client.patch(
        f"/api/v1/projects/{pid}",
        json={"timeline_weeks": 24, "team_size": 2, "complexity": "high",
              "team_experience_years": 0, "budget": 0, "regulated": True,
              "start_date": "2026-02-02"},
    )
    assert patched.status_code == 200
    body = patched.json()
    assert body["timeline_weeks"] == 24
    assert body["team_size"] == 2
    assert body["wbs"]["total_effort_hours"] == 960
    assert body["wbs"]["start_date"] == "2026-02-02"
    assert body["risk_assessment"]["band"] == "critical"
    stored = client.get(f"/api/v1/projects/{pid}").json()
    assert stored["wbs"]["total_effort_hours"] == 960
    assert stored["risk_assessment"]["band"] == "critical"

    unchanged = client.patch(f"/api/v1/projects/{pid}", json={})
    assert unchanged.status_code == 200
    assert unchanged.json()["timeline_weeks"] == 24

    assert client.patch(f"/api/v1/projects/{pid}", json={"timeline_weeks": 0}).status_code == 422
    assert client.patch(f"/api/v1/projects/{pid}", json={"start_date": "bad"}).status_code == 422
    assert client.patch("/api/v1/projects/missing", json={"timeline_weeks": 8}).status_code == 404


# ---- PA07 portfolio summary ------------------------------------------------


def test_summary_counts_projects_bands_and_effort():
    client = make_client()
    empty = client.get("/api/v1/projects/summary")
    assert empty.status_code == 200
    assert empty.json() == {
        "projects": 0,
        "by_band": {"low": 0, "medium": 0, "high": 0, "critical": 0},
        "by_env": {},
        "total_effort_hours": 0,
        "average_risk_score": 0.0,
    }

    client.post("/api/v1/projects", json=LOW_RISK)
    client.post("/api/v1/projects", json={**HIGH_RISK, "target_env": "aws"})
    summary = client.get("/api/v1/projects/summary").json()
    assert summary["projects"] == 2
    assert summary["by_band"]["low"] == 1
    assert summary["by_band"]["critical"] == 1
    assert summary["by_env"] == {"azure": 1, "aws": 1}
    assert summary["total_effort_hours"] == 1120
    assert summary["average_risk_score"] == pytest.approx(
        (engine.assess_risk(**{k: v for k, v in LOW_RISK.items() if k != "name"})["score"]
         + engine.assess_risk(**{k: v for k, v in HIGH_RISK.items() if k != "name"})["score"]) / 2,
        abs=0.001,
    )


# ---- PA02 / PA08 plan exports ----------------------------------------------


def test_plan_markdown_and_csv_exports():
    client = make_client()
    pid = client.post(
        "/api/v1/projects",
        json={"name": "ERP, move", "timeline_weeks": 12, "team_size": 4,
              "start_date": "2026-01-05"},
    ).json()["id"]

    markdown = client.get(f"/api/v1/projects/{pid}/plan/export")
    assert markdown.status_code == 200
    assert markdown.headers["content-type"].startswith("text/markdown")
    text = markdown.text
    assert text.startswith("# Migration plan: ERP, move")
    assert "## 1.0 Assessment" in text
    assert "2026-01-05 to 2026-01-18" in text
    assert "team_member_2 (platform_engineer)" in text
    assert "## Critical path" in text
    assert "1.1 Infrastructure discovery -> 2.1 Target architecture design" in text

    csv_res = client.get(f"/api/v1/projects/{pid}/plan/export", params={"format": "csv"})
    assert csv_res.status_code == 200
    assert csv_res.headers["content-type"].startswith("text/csv")
    rows = list(csv.DictReader(io.StringIO(csv_res.text)))
    assert len(rows) == 11
    assert rows[0]["task_id"] == "1.1"
    assert rows[0]["phase_name"] == "Assessment"
    assert rows[0]["owner"].startswith("team_member_")

    assert client.get(f"/api/v1/projects/{pid}/plan/export", params={"format": "md"}).status_code == 200
    assert client.get(f"/api/v1/projects/{pid}/plan/export", params={"format": "pdf"}).status_code == 422
    assert client.get("/api/v1/projects/none/plan/export").status_code == 404


def test_plan_markdown_handles_missing_wbs():
    project = {"name": "No wbs", "target_env": "azure", "timeline_weeks": 4, "team_size": 2}
    text = report.wbs_markdown(project)
    assert text.startswith("# Migration plan: No wbs")
    assert text.endswith("\n")


# ---- PA03 risk register export ---------------------------------------------


def test_risk_markdown_export():
    client = make_client()
    pid = client.post("/api/v1/projects", json=LOW_RISK).json()["id"]
    res = client.get(f"/api/v1/projects/{pid}/risk/export")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/markdown")
    assert res.text.startswith("# Risk register: Low risk move")
    assert "| ID | Risk | Category | Probability | Impact | Score | Severity | Mitigation |" in res.text
    data_rows = [line for line in res.text.splitlines() if line.startswith("| RISK-")]
    assert len(data_rows) == 5
    scores = [float(line.split("|")[6]) for line in data_rows]
    assert scores == sorted(scores, reverse=True)
    assert client.get("/api/v1/projects/none/risk/export").status_code == 404


def test_plan_and_risk_export_after_patch_use_new_values():
    client = make_client()
    pid = client.post("/api/v1/projects", json={"name": "Move", "timeline_weeks": 4}).json()["id"]
    client.patch(f"/api/v1/projects/{pid}", json={"timeline_weeks": 12})
    csv_res = client.get(f"/api/v1/projects/{pid}/plan/export", params={"format": "csv"})
    rows = list(csv.DictReader(io.StringIO(csv_res.text)))
    assert sum(int(row["effort_hours"]) for row in rows) == 480
