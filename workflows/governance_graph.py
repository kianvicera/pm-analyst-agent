from __future__ import annotations

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from agents.artifacts import generate_artifacts
from agents.extractor import extract_with_azure
from agents.governance import redact_sensitive_data, run_governance_review


class GovernanceState(TypedDict, total=False):
    project_id: str
    run_id: str
    project_name: str
    documents: list[dict[str, str]]
    previous_memory: list[dict[str, Any]]
    created_at: str
    plan: dict[str, Any]
    extraction: dict[str, Any]
    review: dict[str, Any]
    outputs: dict[str, dict[str, Any]]
    approval_status: str


def build_governance_graph(store: Any | None = None) -> Any:
    def planner(state: GovernanceState) -> dict[str, Any]:
        docs = state["documents"]
        safe_documents = []
        for document in docs:
            safe_content, _ = redact_sensitive_data(document["content"])
            safe_documents.append({**document, "content": safe_content})
        return {
            "plan": {
                "phase": "plan_before_execution",
                "steps": [
                    "Inventory uploaded source files and identify their type.",
                    "Reuse prior project decisions and open risks from persistent memory.",
                    "Extract only evidence-linked milestones, RAID items, actions, decisions, and assumptions.",
                    "Check assumptions, evidence support, and sensitive data before drafting artifacts.",
                    "Generate internal registers and stakeholder-facing drafts for human approval.",
                ],
                "source_inventory": [{"filename": d["filename"], "category": d["category"]} for d in docs],
                "previous_memory_runs": len(state.get("previous_memory", [])),
                "prior_decisions_and_open_risks": [
                    {
                        "created_at": run.get("created_at", ""),
                        "decisions": [item.get("title", "") for item in run.get("decisions", [])],
                        "open_risks": [item.get("title", "") for item in run.get("open_risks", [])],
                    }
                    for run in state.get("previous_memory", [])
                ],
                "sensitive_data_redacted_before_model": any(
                    safe["content"] != original["content"] for safe, original in zip(safe_documents, docs)
                ),
            }
        }

    def extractor(state: GovernanceState) -> dict[str, Any]:
        safe_documents = []
        for document in state["documents"]:
            safe_content, _ = redact_sensitive_data(document["content"])
            safe_documents.append({**document, "content": safe_content})
        return {"extraction": extract_with_azure(safe_documents)}

    def governance_reviewer(state: GovernanceState) -> dict[str, Any]:
        safe_documents = [
            {**doc, "content": redact_sensitive_data(doc["content"])[0]} for doc in state["documents"]
        ]
        return {"review": run_governance_review(safe_documents, state["extraction"])}

    def artifact_generator(state: GovernanceState) -> dict[str, Any]:
        return {"outputs": generate_artifacts(state["project_name"], state["extraction"], state["review"])}

    def human_approval(state: GovernanceState) -> dict[str, Any]:
        if store is not None and state["run_id"] not in {run["id"] for run in store.list_runs(state["project_id"])}:
            store.save_run(state)
        return {"approval_status": "awaiting_human_approval"}

    graph = StateGraph(GovernanceState)
    graph.add_node("planner", planner)
    graph.add_node("extractor", extractor)
    graph.add_node("governance_reviewer", governance_reviewer)
    graph.add_node("artifact_generator", artifact_generator)
    graph.add_node("human_approval", human_approval)
    graph.add_edge(START, "planner")
    graph.add_edge("planner", "extractor")
    graph.add_edge("extractor", "governance_reviewer")
    graph.add_edge("governance_reviewer", "artifact_generator")
    graph.add_edge("artifact_generator", "human_approval")
    graph.add_edge("human_approval", END)
    return graph.compile()
