"""Markdown and CSV exports for AutoPMO projects, plans, and risk registers."""

from __future__ import annotations

import csv
import io
from typing import Any


def wbs_markdown(project: dict[str, Any]) -> str:
    """Render the work breakdown structure as a Markdown document."""
    wbs = project.get("wbs") or {}
    lines = [f"# Migration plan: {project.get('name', 'Untitled')}", ""]
    lines.append(f"- Target environment: {project.get('target_env', 'azure')}")
    lines.append(f"- Timeline: {wbs.get('timeline_weeks', project.get('timeline_weeks', '-'))} weeks")
    lines.append(f"- Team size: {wbs.get('team_size', project.get('team_size', '-'))}")
    lines.append(f"- Total effort: {wbs.get('total_effort_hours', '-')} hours")
    if wbs.get("start_date"):
        lines.append(f"- Start date: {wbs['start_date']}")
    lines.append("")
    for phase in wbs.get("phases", []):
        dates = ""
        if phase.get("start_date"):
            dates = f" ({phase['start_date']} to {phase['end_date']})"
        lines.append(
            f"## {phase['id']} {phase['name']} — {phase['duration_weeks']} week(s), "
            f"{phase['effort_hours']} hours{dates}"
        )
        lines += ["", "| Task | Name | Effort hours | Owner |", "| --- | --- | --- | --- |"]
        for task in phase.get("tasks", []):
            lines.append(
                f"| {task['id']} | {task['name']} | {task['effort_hours']} | {task['owner']} |"
            )
        lines.append("")
    path = wbs.get("critical_path") or {}
    if path.get("tasks"):
        chain = " -> ".join(f"{row['id']} {row['name']}" for row in path["tasks"])
        lines += [
            "## Critical path",
            "",
            f"{chain} ({path['total_effort_hours']} hours)",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def wbs_csv(project: dict[str, Any]) -> str:
    """Render one CSV row per task in the work breakdown structure."""
    buffer = io.StringIO()
    columns = ["phase_id", "phase_name", "task_id", "task_name", "effort_hours", "owner"]
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for phase in (project.get("wbs") or {}).get("phases", []):
        for task in phase.get("tasks", []):
            writer.writerow(
                {
                    "phase_id": phase["id"],
                    "phase_name": phase["name"],
                    "task_id": task["id"],
                    "task_name": task["name"],
                    "effort_hours": task["effort_hours"],
                    "owner": task["owner"],
                }
            )
    return buffer.getvalue()


def risk_markdown(project: dict[str, Any], register: list[dict[str, Any]]) -> str:
    """Render a risk register as a Markdown table, highest score first."""
    lines = [
        f"# Risk register: {project.get('name', 'Untitled')}",
        "",
        "| ID | Risk | Category | Probability | Impact | Score | Severity | Mitigation |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in register:
        lines.append(
            f"| {row['id']} | {row['description']} | {row['category']} | "
            f"{row['probability']} | {row['impact']} | {row['score']} | "
            f"{row['severity']} | {row['mitigation']} |"
        )
    return "\n".join(lines) + "\n"
