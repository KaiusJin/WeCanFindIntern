"""Workflow registry: every long-running, interruptible Agent flow."""

from __future__ import annotations

from wecanfindintern.agent.runtime.driver import WorkflowSpec


def workflow_registry() -> dict[str, WorkflowSpec]:
    from wecanfindintern.agent.workflows import (
        confirm_action,
        gap_plan,
        plan_checkin,
        wiki_build,
    )

    specs = [
        WorkflowSpec("confirm_action", "Confirm a change", "确认更改", confirm_action.build),
        WorkflowSpec("wiki_build", "Update Knowledge Wiki", "更新知识库", wiki_build.build),
        WorkflowSpec("gap_plan", "Gap Analysis & Plan", "差距分析与成长计划", gap_plan.build),
        WorkflowSpec("plan_checkin", "Weekly Plan Check-in", "每周计划复盘", plan_checkin.build),
    ]
    return {spec.name: spec for spec in specs}
