from api import engine


def test_wbs_scales_with_timeline_and_team():
    small = engine.build_wbs("A", "azure", 6, 2)
    large = engine.build_wbs("A", "azure", 12, 8)
    assert small["total_effort_hours"] == 240
    assert large["total_effort_hours"] == 480
    assert [p["id"] for p in small["phases"]] == ["1.0", "2.0", "3.0", "4.0"]


def test_risk_score_is_deterministic():
    first = engine.assess_risk("medium", 4, 12, 80000, False)
    second = engine.assess_risk("medium", 4, 12, 80000, False)
    assert first == second


def test_risk_bands_cover_range():
    assert engine.risk_band(0.1) == "low"
    assert engine.risk_band(0.35) == "medium"
    assert engine.risk_band(0.55) == "high"
    assert engine.risk_band(0.9) == "critical"


def test_risk_responds_to_inputs():
    safe = engine.assess_risk("low", 10, 24, 200000, False)
    risky = engine.assess_risk("high", 0, 4, None, True)
    assert safe["score"] < risky["score"]
    assert risky["band"] == "critical"
    assert risky["mitigations"]


def test_risk_register_is_sorted_and_complete():
    project = {
        "name": "x",
        "risk_assessment": engine.assess_risk("high", 1, 8, 20000, True),
    }
    register = engine.risk_register(project)
    assert len(register) == 5
    assert register[0]["score"] >= register[-1]["score"]
    for item in register:
        assert item["mitigation"]
        assert item["severity"] in {"low", "medium", "high"}
