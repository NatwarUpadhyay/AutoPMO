"""Deterministic planning and risk logic for AutoPMO.

No LLM and no external service is needed. Every number below comes from a
fixed rule, so the same input always gives the same output. This keeps the
MVP testable and keeps an LLM optional (see agents/ for the experimental
LangChain agents).
"""

from __future__ import annotations

from typing import Any, Dict, List

RISK_WEIGHTS: Dict[str, float] = {
    "complexity": 0.30,
    "team_experience": 0.25,
    "schedule": 0.20,
    "budget": 0.15,
    "compliance": 0.10,
}

COMPLEXITY_SCORE = {"low": 0.2, "medium": 0.5, "high": 0.8}

# Effort split across phases (hours per week of project timeline).
PHASES = [
    ("1.0", "Assessment", 0.20, [
        ("1.1", "Infrastructure discovery", 0.45),
        ("1.2", "Application inventory", 0.35),
        ("1.3", "Security and compliance baseline", 0.20),
    ]),
    ("2.0", "Planning", 0.15, [
        ("2.1", "Target architecture design", 0.55),
        ("2.2", "Migration wave plan", 0.45),
    ]),
    ("3.0", "Execution", 0.45, [
        ("3.1", "Landing zone and environment setup", 0.25),
        ("3.2", "Workload migration", 0.50),
        ("3.3", "Data migration", 0.25),
    ]),
    ("4.0", "Validation", 0.20, [
        ("4.1", "Integration testing", 0.45),
        ("4.2", "Performance testing", 0.25),
        ("4.3", "Cutover and handover", 0.30),
    ]),
]

HOURS_PER_WEEK = 40.0


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def risk_band(score: float) -> str:
    if score >= 0.70:
        return "critical"
    if score >= 0.50:
        return "high"
    if score >= 0.30:
        return "medium"
    return "low"


def build_wbs(
    name: str,
    target_env: str = "azure",
    timeline_weeks: int = 12,
    team_size: int = 4,
) -> Dict[str, Any]:
    """Build a work breakdown structure scaled to timeline and team size."""
    total_hours = float(timeline_weeks) * HOURS_PER_WEEK
    phases: List[Dict[str, Any]] = []
    for phase_id, phase_name, phase_share, tasks in PHASES:
        phase_hours = round(total_hours * phase_share)
        phase_tasks = [
            {
                "id": task_id,
                "name": task_name,
                "effort_hours": round(phase_hours * task_share),
                "owner": "unassigned",
            }
            for task_id, task_name, task_share in tasks
        ]
        phases.append(
            {
                "id": phase_id,
                "name": phase_name,
                "duration_weeks": max(1, round(timeline_weeks * phase_share)),
                "effort_hours": phase_hours,
                "tasks": phase_tasks,
            }
        )
    return {
        "project": name,
        "target_env": target_env,
        "timeline_weeks": timeline_weeks,
        "team_size": team_size,
        "total_effort_hours": round(total_hours),
        "phases": phases,
    }


def assess_risk(
    complexity: str = "medium",
    team_experience_years: float = 3.0,
    timeline_weeks: int = 12,
    budget: float | None = None,
    regulated: bool = False,
) -> Dict[str, Any]:
    """Score delivery risk from 0 (safe) to 1 (critical) with fixed weights."""
    complexity = complexity.lower() if complexity else "medium"
    complexity_score = COMPLEXITY_SCORE.get(complexity, 0.5)

    # 0 years -> 1.0, 10+ years -> 0.0. More experience means less risk.
    experience_score = _clamp(1.0 - (float(team_experience_years) / 10.0))

    # A short timeline for a large scope adds risk; 12 weeks is neutral.
    schedule_score = _clamp(1.0 - (float(timeline_weeks) / 24.0))

    # No budget figure is treated as an unknown (medium) risk.
    if budget is None:
        budget_score = 0.5
    else:
        budget_score = _clamp(1.0 - (float(budget) / 100000.0))

    compliance_score = 0.8 if regulated else 0.2

    factors = {
        "complexity": round(complexity_score, 3),
        "team_experience": round(experience_score, 3),
        "schedule": round(schedule_score, 3),
        "budget": round(budget_score, 3),
        "compliance": round(compliance_score, 3),
    }
    score = _clamp(
        sum(factors[key] * weight for key, weight in RISK_WEIGHTS.items())
    )
    band = risk_band(score)

    mitigations: List[str] = []
    if factors["complexity"] >= 0.5:
        mitigations.append("Split the migration into smaller waves and prove one first.")
    if factors["team_experience"] >= 0.5:
        mitigations.append("Add a pair of experienced engineers or a mentor.")
    if factors["schedule"] >= 0.5:
        mitigations.append("Add buffer weeks or reduce scope for the first release.")
    if factors["budget"] >= 0.5:
        mitigations.append("Set an explicit budget and review burn every sprint.")
    if factors["compliance"] >= 0.5:
        mitigations.append("Bring security and compliance reviews into phase 1.")
    if not mitigations:
        mitigations.append("Keep the current plan and review risk every two weeks.")

    return {
        "score": round(score, 3),
        "band": band,
        "confidence": 0.8,
        "factors": factors,
        "weights": RISK_WEIGHTS,
        "mitigations": mitigations,
    }


def risk_register(project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Turn a risk assessment into a small PMBOK-style risk register."""
    assessment = project.get("risk_assessment") or assess_risk(
        complexity=project.get("complexity", "medium"),
        team_experience_years=project.get("team_experience_years", 3.0),
        timeline_weeks=project.get("timeline_weeks", 12),
        budget=project.get("budget"),
        regulated=project.get("regulated", False),
    )
    factors = assessment["factors"]
    entries = [
        ("RISK-001", "Team lacks experience with the target platform", "resource",
         factors["team_experience"], 4, "Add experienced engineers and a training plan."),
        ("RISK-002", "Legacy integrations are more complex than expected", "technical",
         factors["complexity"], 4, "Build a proof of concept for the hardest integration."),
        ("RISK-003", "Timeline has too little buffer", "schedule",
         factors["schedule"], 3, "Add 15-20% buffer or move scope to a later wave."),
        ("RISK-004", "Budget overrun is not visible early", "budget",
         factors["budget"], 3, "Track burn weekly against the approved budget."),
        ("RISK-005", "Compliance requirements are unclear", "security",
         factors["compliance"], 5, "Run an early security review with the compliance team."),
    ]
    register = []
    for risk_id, description, category, probability, impact, mitigation in entries:
        score = round(probability * impact, 2)
        register.append(
            {
                "id": risk_id,
                "description": description,
                "category": category,
                "probability": round(probability, 2),
                "impact": impact,
                "score": score,
                "severity": "high" if score >= 2.5 else "medium" if score >= 1.5 else "low",
                "mitigation": mitigation,
            }
        )
    register.sort(key=lambda item: item["score"], reverse=True)
    return register
