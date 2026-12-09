from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agents.artifacts import APPROVAL_REQUIRED, build_exports, generate_artifacts
from agents.documents import DocumentError, parse_document
from agents.extractor import extract_locally
from agents.governance import redact_sensitive_data, run_governance_review
from agents.storage import ProjectStore
from workflows.governance_graph import build_governance_graph


class GovernanceTests(unittest.TestCase):
    def test_local_extraction_links_items_to_verbatim_source(self) -> None:
        documents = [{
            "filename": "notes.txt",
            "category": "Scope notes",
            "content": "Risk: API approval may delay UAT. Owner: Priya Shah. Target date: 2026-09-14.",
        }]
        extracted = extract_locally(documents)
        self.assertTrue(extracted["risks"])
        self.assertIn(extracted["risks"][0]["evidence"], documents[0]["content"])
        self.assertEqual(extracted["risks"][0]["owner"], "Priya Shah")
        review = run_governance_review(documents, extracted)
        self.assertEqual(review["overall_status"], "attention_required")

    def test_sensitive_data_is_redacted_without_echoing_values(self) -> None:
        text = "Contact alex@example.com; SSN 123-45-6789. UAT target is 2026-09-14."
        redacted, labels = redact_sensitive_data(text)
        self.assertNotIn("alex@example.com", redacted)
        self.assertNotIn("123-45-6789", redacted)
        self.assertIn("2026-09-14", redacted)
        self.assertEqual(set(labels), {"email addresses", "SSNs"})

    def test_unverifiable_evidence_fails_governance(self) -> None:
        docs = [{"filename": "source.txt", "category": "Other", "content": "A decision was approved."}]
        extraction = extract_locally(docs)
        extraction["decisions"][0]["evidence"] = "The project is complete."
        extraction["project_summary"] = "Unsupported project statement."
        review = run_governance_review(docs, extraction)
        evidence_check = next(item for item in review["checks"] if item["name"] == "Evidence support")
        self.assertEqual(evidence_check["status"], "fail")
        self.assertEqual(len(evidence_check["details"]), 2)

    def test_pending_stakeholder_artifacts_are_excluded_from_all_exports(self) -> None:
        extraction = extract_locally([{
            "filename": "source.txt", "category": "Other", "content": "Decision: phased rollout approved."
        }])
        outputs = generate_artifacts("Example", extraction, {"overall_status": "clear"})
        markdown, workbook_bytes, powerpoint_bytes = build_exports(outputs, {})
        self.assertNotIn("Escalation Email", markdown)
        self.assertNotIn("Steering Committee Update", markdown)
        self.assertIn("RAID Register", markdown)
        from openpyxl import load_workbook
        from pptx import Presentation
        self.assertNotIn("Escalation Email", load_workbook(__import__("io").BytesIO(workbook_bytes)).sheetnames)
        self.assertGreater(len(Presentation(__import__("io").BytesIO(powerpoint_bytes)).slides), 0)
        approved = {key: key in APPROVAL_REQUIRED for key in outputs}
        approved_markdown, _, _ = build_exports(outputs, approved)
        self.assertIn("Steering Committee Update", approved_markdown)

    def test_memory_and_approval_persist_across_store_instances(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory) / "memory.sqlite3")
            project_id = store.create_project("Persistent project")
            store.add_document(project_id, "notes.txt", "Scope notes", "Milestone: UAT on 2026-09-14.")
            docs = store.list_documents(project_id)
            self.assertEqual(docs[0]["content"], "Milestone: UAT on 2026-09-14.")
            run = {
                "run_id": "run-1", "project_id": project_id, "documents": docs,
                "plan": {"steps": ["plan first"]}, "extraction": {"project_summary": "summary"},
                "review": {"overall_status": "clear", "checks": []},
                "outputs": {"escalation_email": {"approval_required": True, "content": "draft"}},
            }
            store.save_run(run)
            reopened = ProjectStore(Path(directory) / "memory.sqlite3")
            reopened.set_approval("run-1", "escalation_email", "approved", "Reviewer")
            self.assertEqual(reopened.get_latest_run(project_id)["plan"]["steps"], ["plan first"])
            self.assertEqual(reopened.get_approvals("run-1")["escalation_email"]["status"], "approved")
            self.assertEqual(reopened.get_run("run-1")["status"], "approved")

    def test_graph_plans_before_extraction_and_persists_approval_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = ProjectStore(Path(directory) / "graph.sqlite3")
            project_id = store.create_project("Graph project")
            documents = [{
                "filename": "meeting.txt",
                "category": "Meeting transcript",
                "content": "Risk: API approval may delay UAT. Owner: Priya Shah. Target date: 2026-09-14.\n"
                "Assumption: The test environment is available.",
            }]
            store.add_document(project_id, documents[0]["filename"], documents[0]["category"], documents[0]["content"])
            result = build_governance_graph(store).invoke({
                "project_id": project_id,
                "run_id": "graph-run",
                "project_name": "Graph project",
                "documents": documents,
                "previous_memory": [],
                "created_at": "2026-06-19T00:00:00+00:00",
            })
            self.assertEqual(result["plan"]["phase"], "plan_before_execution")
            self.assertEqual(result["extraction"]["risks"][0]["owner"], "Priya Shah")
            self.assertEqual(result["approval_status"], "awaiting_human_approval")
            saved = store.get_run("graph-run")
            self.assertEqual(saved["status"], "awaiting_human_approval")
            self.assertIn("escalation_email", saved["outputs"])

    def test_sample_files_flow_into_all_requested_artifacts(self) -> None:
        sample_dir = Path(__file__).parent.parent / "data" / "sample_data"
        documents = []
        for filename, category in (
            ("scope_notes.md", "Scope notes"),
            ("meeting_transcript.txt", "Meeting transcript"),
            ("weekly_status.csv", "Weekly status"),
        ):
            content = (sample_dir / filename).read_bytes()
            documents.append({"filename": filename, "category": category, "content": parse_document(filename, content)})
        extraction = extract_locally(documents)
        review = run_governance_review(documents, extraction)
        outputs = generate_artifacts("Northstar", extraction, review)
        self.assertEqual(len(outputs), 7)
        self.assertTrue(extraction["milestones"])
        self.assertTrue(extraction["risks"])
        self.assertTrue(extraction["actions"])
        self.assertTrue(extraction["dependencies"])
        self.assertTrue(extraction["decisions"])
        self.assertEqual(extraction["milestones"][0]["due_date"], "2026-09-14")
        self.assertIn("Project objective:", extraction["project_summary"])
        self.assertEqual(review["overall_status"], "clear")

    def test_text_parser_rejects_empty_and_unsupported_uploads(self) -> None:
        with self.assertRaises(DocumentError):
            parse_document("notes.txt", b"")
        with self.assertRaises(DocumentError):
            parse_document("notes.exe", b"content")
        self.assertEqual(parse_document("notes.txt", b"hello"), "hello")


if __name__ == "__main__":
    unittest.main()
