"""Workflow registry: every long-running, interruptible Agent flow."""

from __future__ import annotations

from wecanfindintern.agent.runtime.driver import WorkflowSpec


def workflow_registry() -> dict[str, WorkflowSpec]:
    from wecanfindintern.agent.workflows import confirm_action, wiki_build

    specs = [
        WorkflowSpec("confirm_action", "Confirm a change", "确认更改", confirm_action.build),
        WorkflowSpec("wiki_build", "Update Knowledge Wiki", "更新知识库", wiki_build.build),
    ]
    return {spec.name: spec for spec in specs}
