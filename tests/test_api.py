from fastapi.testclient import TestClient

from api.main import create_app
from api.store import MemoryStore


def make_client():
    return TestClient(create_app(MemoryStore()))


def test_health_reports_memory_storage():
    res = make_client().get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["storage"] == "memory"


def test_create_project_returns_plan_and_risk():
    client = make_client()
    res = client.post(
        "/api/v1/projects",
        json={"name": "ERP move", "target_env": "azure", "timeline_weeks": 10,
              "team_experience_years": 2, "complexity": "high"},
    )
    assert res.status_code == 201
    body = res.json()
    assert body["id"]
    assert body["wbs"]["total_effort_hours"] == 400
    assert [p["name"] for p in body["wbs"]["phases"]] == [
        "Assessment", "Planning", "Execution", "Validation"
    ]
    assert 0 <= body["risk_assessment"]["score"] <= 1
    assert body["risk_assessment"]["band"] in {"low", "medium", "high", "critical"}


def test_create_project_validates_input():
    res = make_client().post("/api/v1/projects", json={"name": ""})
    assert res.status_code == 422
    res = make_client().post(
        "/api/v1/projects", json={"name": "x", "complexity": "extreme"}
    )
    assert res.status_code == 422


def test_get_list_delete_project():
    client = make_client()
    pid = client.post("/api/v1/projects", json={"name": "Lift and shift"}).json()["id"]
    assert client.get(f"/api/v1/projects/{pid}").status_code == 200
    assert len(client.get("/api/v1/projects").json()) == 1
    assert client.delete(f"/api/v1/projects/{pid}").status_code == 204
    assert client.get(f"/api/v1/projects/{pid}").status_code == 404
    assert client.delete(f"/api/v1/projects/{pid}").status_code == 404


def test_project_plan_and_risk_endpoints():
    client = make_client()
    pid = client.post("/api/v1/projects", json={"name": "SAP upgrade"}).json()["id"]

    plan = client.post(f"/api/v1/projects/{pid}/plan").json()
    assert plan["wbs"]["phases"][0]["tasks"][0]["id"] == "1.1"

    risk = client.post(f"/api/v1/projects/{pid}/risk").json()
    assert len(risk["risk_register"]) == 5
    scores = [r["score"] for r in risk["risk_register"]]
    assert scores == sorted(scores, reverse=True)


def test_plan_endpoint_recomputes_from_current_project_fields():
    from fastapi.testclient import TestClient

    from api.main import create_app
    from api.store import MemoryStore

    store = MemoryStore()
    client = TestClient(create_app(store))
    pid = client.post(
        "/api/v1/projects",
        json={"name": "ERP move", "timeline_weeks": 6, "team_size": 4},
    ).json()["id"]
    stored = store.get(pid)
    stored["timeline_weeks"] = 24
    store.put(pid, stored)

    plan = client.post(f"/api/v1/projects/{pid}/plan").json()
    assert plan["wbs"]["timeline_weeks"] == 24
    assert plan["wbs"]["total_effort_hours"] == 960
    assert store.get(pid)["wbs"]["total_effort_hours"] == 960


def test_missing_project_returns_404():
    client = make_client()
    assert client.post("/api/v1/projects/nope/plan").status_code == 404
    assert client.post("/api/v1/projects/nope/risk").status_code == 404


def test_agent_execute_planning_and_risk():
    client = make_client()
    res = client.post(
        "/api/v1/agents/execute",
        json={"agent": "planning", "payload": {"name": "Move", "timeline_weeks": 6}},
    )
    assert res.status_code == 200
    assert res.json()["result"]["wbs"]["total_effort_hours"] == 240

    res = client.post(
        "/api/v1/agents/execute",
        json={"agent": "risk", "payload": {"complexity": "low", "team_experience_years": 10}},
    )
    assert res.json()["result"]["risk"]["band"] == "low"

    res = client.post("/api/v1/agents/execute", json={"agent": "unknown"})
    assert res.status_code == 400


def test_model_predict_risk_predictor():
    client = make_client()
    res = client.get(
        "/api/v1/models/predict",
        params={"model": "risk_predictor", "complexity": "high",
                "team_experience_years": 0, "timeline_weeks": 4,
                "budget": 1000, "regulated": "true"},
    )
    assert res.status_code == 200
    assert res.json()["prediction"]["band"] == "critical"
    bad = client.get("/api/v1/models/predict", params={"model": "other"})
    assert bad.status_code == 400


def test_create_store_falls_back_to_memory_when_redis_unreachable():
    from api.store import create_store

    store = create_store("redis://127.0.0.1:1/0")
    assert store.kind == "memory"
