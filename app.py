from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st

from agents.artifacts import APPROVAL_REQUIRED, build_exports
from agents.documents import DocumentError, parse_document
from agents.governance import SENSITIVE_PATTERNS
from agents.storage import ProjectStore
from workflows.governance_graph import build_governance_graph


ROOT = Path(__file__).parent
STORE = ProjectStore(Path(os.getenv("PM_AGENT_DB", str(ROOT / "data" / "pm_governance.sqlite3"))))
MAX_UPLOAD_MB = int(os.getenv("PM_AGENT_MAX_UPLOAD_MB", "15"))
ARTIFACT_TITLES = {
    "project_charter_summary": "Project Charter Summary",
    "raid_register": "RAID Register",
    "meeting_action_log": "Meeting Action Log",
    "weekly_status_report": "Weekly Status Report",
    "escalation_email": "Escalation Email",
    "steering_committee_update": "Steering Committee Update",
    "delivery_deck_outline": "Delivery Deck Outline",
}


def _render_approved_artifacts(
    run_id: str, outputs: dict[str, dict[str, object]], approvals: dict[str, dict[str, str]]
) -> None:
    for key, artifact in outputs.items():
        approved = approvals.get(key, {}).get("status") == "approved"
        title = ARTIFACT_TITLES[key]
        if key in APPROVAL_REQUIRED and not approved:
            st.warning(f"{title} is a draft and is not approved for distribution.")
            with st.expander(f"Review draft: {title}"):
                st.markdown(str(artifact["content"]))
                reviewer = st.text_input("Reviewer", key=f"reviewer_{run_id}_{key}")
                notes = st.text_area("Review notes (optional)", key=f"notes_{run_id}_{key}")
                left, right = st.columns(2)
                if left.button(f"Approve {title}", key=f"approve_{run_id}_{key}"):
                    if not reviewer.strip():
                        st.error("Enter the approver's name before approving.")
                    else:
                        STORE.set_approval(run_id, key, "approved", reviewer.strip(), notes)
                        st.rerun()
                if right.button(f"Reject {title}", key=f"reject_{run_id}_{key}"):
                    if not reviewer.strip():
                        st.error("Enter the reviewer’s name before rejecting.")
                    else:
                        STORE.set_approval(run_id, key, "rejected", reviewer.strip(), notes)
                        st.rerun()
            continue

        with st.expander(title, expanded=key == "project_charter_summary"):
            st.markdown(str(artifact["content"]))
            if key in APPROVAL_REQUIRED and approved:
                approval = approvals[key]
                st.success(f"Approved by {approval['reviewer']} on {approval['reviewed_at']}.")
            elif key in APPROVAL_REQUIRED:
                st.info("Internal preview only; not approved for distribution.")

    approved_map = {
        key: approvals.get(key, {}).get("status") == "approved"
        for key in outputs
        if key in APPROVAL_REQUIRED
    }
    md, xlsx, pptx = build_exports(outputs, approved_map)
    col1, col2, col3 = st.columns(3)
    col1.download_button("Download Markdown", md, "governance_outputs.md", "text/markdown", key=f"md_{run_id}")
    col2.download_button(
        "Download Excel", xlsx, "governance_registers.xlsx",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", key=f"xlsx_{run_id}",
    )
    col3.download_button(
        "Download PowerPoint outline", pptx, "delivery_deck_outline.pptx",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation", key=f"pptx_{run_id}",
    )
    st.caption("Pending or rejected stakeholder-facing content is excluded from all downloads.")


def main() -> None:
    st.set_page_config(page_title="PM Delivery Governance Agent", page_icon="📋", layout="wide")
    st.title("📋 PM Delivery Governance Agent")
    st.caption("Evidence-grounded delivery planning, governance artifacts, persistent project memory, and human review.")

    with st.sidebar:
        st.subheader("Project")
        projects = STORE.list_projects()
        project_options = {f"{p['name']} · {p['id'][:8]}": p["id"] for p in projects}
        selected_label = st.selectbox("Open project", ["＋ Create a project"] + list(project_options))
        if selected_label == "＋ Create a project":
            with st.form("create_project"):
                project_name = st.text_input("Project name")
                create_clicked = st.form_submit_button("Create project")
            if create_clicked:
                if not project_name.strip():
                    st.error("Enter a project name.")
                else:
                    project_id = STORE.create_project(project_name.strip())
                    st.session_state["project_id"] = project_id
                    st.rerun()
            project_id = st.session_state.get("project_id")
        else:
            project_id = project_options[selected_label]
            st.session_state["project_id"] = project_id

        st.divider()
        st.caption("Azure OpenAI is optional. Without credentials, extraction uses a local, evidence-linked rules mode.")
        azure_ready = all(os.getenv(name) for name in (
            "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY",
            "AZURE_OPENAI_API_VERSION", "AZURE_OPENAI_DEPLOYMENT",
        ))
        st.caption("Azure OpenAI: configured" if azure_ready else "Azure OpenAI: not configured")
        st.caption(f"Upload limit: {MAX_UPLOAD_MB} MB per file")

    project_id = st.session_state.get("project_id")
    if not project_id:
        st.info("Create or select a project to begin.")
        return

    project = STORE.get_project(project_id)
    if project is None:
        st.error("The selected project no longer exists. Choose another project.")
        return
    st.header(project["name"])
    tabs = st.tabs(["Documents & Plan", "Governance Review", "Artifacts & Approval", "Project Memory"])

    with tabs[0]:
        uploads = st.file_uploader(
            "Upload scope notes, meeting transcripts, and weekly status files",
            type=["txt", "md", "csv", "json", "docx", "pdf", "xlsx"],
            accept_multiple_files=True,
        )
        category = st.selectbox("Document type for these uploads", ["Scope notes", "Meeting transcript", "Weekly status", "Other"])
        if st.button("Save uploaded documents", disabled=not uploads):
            saved = 0
            for uploaded in uploads or []:
                if uploaded.size > MAX_UPLOAD_MB * 1024 * 1024:
                    st.error(f"{uploaded.name} exceeds the {MAX_UPLOAD_MB} MB limit.")
                    continue
                try:
                    content = parse_document(uploaded.name, uploaded.getvalue())
                    STORE.add_document(project_id, uploaded.name, category, content)
                    saved += 1
                except DocumentError as exc:
                    st.error(f"Could not read {uploaded.name}: {exc}")
            if saved:
                st.success(f"Saved {saved} document(s) to this project's persistent memory.")
                st.rerun()

        documents = STORE.list_documents(project_id)
        if not documents:
            st.info("Upload at least one source document. Sample files are in the data/sample_data folder.")
        else:
            st.write(f"{len(documents)} document(s) available to the planning workflow.")
            with st.expander("Saved source documents"):
                for doc in documents:
                    st.write(f"**{doc['filename']}** · {doc['category']} · {doc['created_at']}")

        if st.button("Plan and analyze project", type="primary", disabled=not documents):
            with st.spinner("Planning first, then extracting and reviewing evidence…"):
                try:
                    run_id = str(uuid.uuid4())
                    sources = [
                        {"filename": d["filename"], "category": d["category"], "content": d["content"]}
                        for d in documents
                    ]
                    previous_memory = STORE.get_project_memory(project_id, limit=5)
                    graph = build_governance_graph(STORE)
                    result = graph.invoke({
                        "project_id": project_id,
                        "run_id": run_id,
                        "project_name": project["name"],
                        "documents": sources,
                        "previous_memory": previous_memory,
                        "created_at": datetime.now(timezone.utc).isoformat(),
                    })
                    st.success("Analysis complete. Stakeholder-facing drafts remain gated pending approval.")
                except Exception as exc:
                    st.error(f"Analysis failed: {exc}")

    with tabs[1]:
        run = STORE.get_latest_run(project_id)
        if not run:
            st.info("Run the planning and analysis workflow to see governance checks.")
        else:
            review = run["review"]
            st.subheader("Governance checks")
            st.write(f"Overall: **{review['overall_status']}**")
            for check in review["checks"]:
                if check["status"] == "pass":
                    st.success(f"{check['name']}: {check['message']}")
                elif check["status"] == "warning":
                    st.warning(f"{check['name']}: {check['message']}")
                else:
                    st.error(f"{check['name']}: {check['message']}")
            st.subheader("Evidence-linked extraction")
            st.json(run["extraction"])

    with tabs[2]:
        runs = STORE.list_runs(project_id, limit=20)
        run_map = {f"{r['created_at']} · {r['id'][:8]}": r["id"] for r in runs}
        if not run_map:
            st.info("No generated artifacts yet.")
        else:
            chosen = st.selectbox("Analysis run", list(run_map), key=f"artifact_run_{project_id}")
            run = STORE.get_run(run_map[chosen])
            approvals = STORE.get_approvals(run["id"])
            st.caption(f"Run status: {run['status']} · Planning and review are stored with this run.")
            for key, approval in approvals.items():
                if approval["status"] == "rejected":
                    st.error(f"{ARTIFACT_TITLES[key]} was rejected by {approval['reviewer']}; it is excluded from exports.")
            _render_approved_artifacts(run["id"], run["outputs"], approvals)

    with tabs[3]:
        st.subheader("Persistent project memory")
        st.caption("Documents and analysis runs are stored in the local SQLite database and reused in later sessions.")
        st.write(f"Database: `{STORE.path}`")
        runs = STORE.list_runs(project_id, limit=10)
        if runs:
            for item in runs:
                with st.expander(f"{item['created_at']} · {item['status']} · {item['id'][:8]}"):
                    st.write(item["plan"]["steps"])
                    st.write(f"Sources: {', '.join(item['source_names'])}")
        else:
            st.info("No prior runs for this project.")

    st.caption(
        f"Sensitive-data detection patterns active: {', '.join(pattern.label for pattern in SENSITIVE_PATTERNS)}. "
        "Detected values are never shown in governance findings."
    )


if __name__ == "__main__":
    main()
