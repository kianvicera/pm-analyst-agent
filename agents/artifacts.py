from __future__ import annotations

from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment
from pptx import Presentation
from pptx.util import Inches, Pt


APPROVAL_REQUIRED = {
    "project_charter_summary",
    "weekly_status_report",
    "escalation_email",
    "steering_committee_update",
    "delivery_deck_outline",
}
TITLES = {
    "project_charter_summary": "Project Charter Summary",
    "raid_register": "RAID Register",
    "meeting_action_log": "Meeting Action Log",
    "weekly_status_report": "Weekly Status Report",
    "escalation_email": "Escalation Email",
    "steering_committee_update": "Steering Committee Update",
    "delivery_deck_outline": "Delivery Deck Outline with Speaker Notes",
}


def _table(headers: list[str], rows: list[list[str]]) -> str:
    escaped = lambda value: str(value).replace("|", r"\|").replace("\n", " ")
    output = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    output.extend("| " + " | ".join(escaped(cell) for cell in row) + " |" for row in rows)
    return "\n".join(output)


def _items(extraction: dict[str, Any], category: str) -> list[dict[str, str]]:
    return extraction.get(category, [])


def _summary_list(extraction: dict[str, Any], category: str, empty: str = "None identified from sources.") -> str:
    items = _items(extraction, category)
    if not items:
        return f"- {empty}"
    return "\n".join(
        f"- {item.get('title', item.get('description', 'Item'))} "
        f"(Owner: {item.get('owner', 'Unassigned')}; Due: {item.get('due_date', 'Not stated')}; "
        f"Source: {item.get('source', 'Unknown')})"
        for item in items
    )


def generate_artifacts(project_name: str, extraction: dict[str, Any], review: dict[str, Any]) -> dict[str, dict[str, Any]]:
    charter = "\n".join([
        f"# {TITLES['project_charter_summary']}: {project_name}",
        "",
        "## Summary",
        extraction.get("project_summary") or "Not stated in source material.",
        "",
        "## Milestones",
        _summary_list(extraction, "milestones"),
        "",
        "## Decisions",
        _summary_list(extraction, "decisions"),
        "",
        "## Assumptions and open validation",
        _summary_list(extraction, "assumptions", "No explicit assumptions found; scope and constraints need validation."),
    ])
    raid_rows = []
    raid_labels = {"risks": "Risk", "issues": "Issue", "dependencies": "Dependency"}
    for kind in ("risks", "issues", "dependencies"):
        raid_rows.extend([
            [raid_labels[kind], item["title"], item["owner"], item["due_date"], item["status"], item["source"]]
            for item in _items(extraction, kind)
        ])
    raid = "# RAID Register\n\n" + _table(
        ["Type", "Description", "Owner", "Due date", "Status", "Source"],
        raid_rows or [["-", "No RAID items identified from sources.", "Unassigned", "Not stated", "Open", "-"]],
    )
    actions = _items(extraction, "actions")
    action_log = "# Meeting Action Log\n\n" + _table(
        ["Action", "Owner", "Due date", "Status", "Source"],
        [[x["title"], x["owner"], x["due_date"], x["status"], x["source"]] for x in actions]
        or [["No actions identified from sources.", "Unassigned", "Not stated", "Open", "-"]],
    )
    status = "\n".join([
        f"# {TITLES['weekly_status_report']}: {project_name}",
        "",
        f"**Overall status:** Not stated in sources (governance review: {review['overall_status']}).",
        "",
        "## Progress and milestones",
        _summary_list(extraction, "milestones"),
        "",
        "## Risks and issues",
        _summary_list(extraction, "risks") + "\n" + _summary_list(extraction, "issues"),
        "",
        "## Decisions and actions",
        _summary_list(extraction, "decisions") + "\n" + _summary_list(extraction, "actions"),
        "",
        "## Assumptions / information needed",
        _summary_list(extraction, "assumptions", "No assumptions stated; confirm current dates, RAG status, and forecast."),
    ])
    top_risk = _items(extraction, "risks") + _items(extraction, "issues")
    escalation = "\n".join([
        f"# {TITLES['escalation_email']}",
        "",
        "**Draft — requires human approval before distribution.**",
        "",
        "**To:** [Confirm recipient]  ",
        f"**Subject:** Decision/support requested — {project_name}",
        "",
        "Hello [Stakeholder],",
        "",
        "We are requesting support on the following source-reported delivery concern(s):",
        _summary_list({"risks": top_risk}, "risks", "No risks or issues were identified in the supplied sources."),
        "",
        "Please confirm the decision, owner, and required-by date. These details were not inferred where absent from source material.",
        "",
        "Regards,  \n[Project lead]",
    ])
    steering = "\n".join([
        f"# {TITLES['steering_committee_update']}: {project_name}",
        "",
        "**Draft — requires human approval before distribution.**",
        "",
        "## Executive summary",
        extraction.get("project_summary") or "Not stated in source material.",
        "",
        "## Milestones",
        _summary_list(extraction, "milestones"),
        "",
        "## Decisions requested",
        _summary_list(extraction, "decisions", "No decision requests explicitly captured; confirm whether action is required."),
        "",
        "## Key risks, issues, and dependencies",
        _summary_list(extraction, "risks") + "\n" + _summary_list(extraction, "issues") + "\n" + _summary_list(extraction, "dependencies"),
        "",
        "## Governance attention",
        f"Review outcome: {review['overall_status']}. Validate all warnings and confirm missing project assumptions before circulation.",
    ])
    deck = "\n".join([
        f"# {TITLES['delivery_deck_outline']}: {project_name}",
        "",
        "**Draft — requires human approval before distribution.**",
        "",
        "## Slide 1 — Executive summary",
        f"- {extraction.get('project_summary') or 'Project summary not stated in sources.'}",
        "- Speaker notes: Brief the committee using only the supplied source material; confirm current overall status.",
        "",
        "## Slide 2 — Milestones and plan",
        _summary_list(extraction, "milestones"),
        "- Speaker notes: Dates not stated in source material should be confirmed before presenting.",
        "",
        "## Slide 3 — RAID and dependencies",
        _summary_list(extraction, "risks") + "\n" + _summary_list(extraction, "issues") + "\n" + _summary_list(extraction, "dependencies"),
        "- Speaker notes: Confirm accountable owners and mitigation plans for open items.",
        "",
        "## Slide 4 — Decisions and actions",
        _summary_list(extraction, "decisions") + "\n" + _summary_list(extraction, "actions"),
        "- Speaker notes: Confirm decision authority and action due dates.",
        "",
        "## Slide 5 — Governance and asks",
        f"- Review outcome: {review['overall_status']}",
        "- Speaker notes: Resolve flagged assumptions and evidence gaps before sharing externally.",
    ])
    raw = {
        "project_charter_summary": charter,
        "raid_register": raid,
        "meeting_action_log": action_log,
        "weekly_status_report": status,
        "escalation_email": escalation,
        "steering_committee_update": steering,
        "delivery_deck_outline": deck,
    }
    return {
        key: {
            "title": TITLES[key],
            "content": value,
            "approval_required": key in APPROVAL_REQUIRED,
            "source_names": sorted({x.get("source", "") for category in (
                "milestones", "risks", "issues", "actions", "dependencies", "decisions", "assumptions"
            ) for x in _items(extraction, category) if x.get("source")}),
        }
        for key, value in raw.items()
    }


def render_artifact(key: str, artifact: dict[str, Any]) -> str:
    return str(artifact["content"])


def build_exports(
    outputs: dict[str, dict[str, Any]], approved: dict[str, bool]
) -> tuple[str, bytes, bytes]:
    included = {
        key: artifact for key, artifact in outputs.items()
        if key not in APPROVAL_REQUIRED or approved.get(key, False)
    }
    markdown = "\n\n---\n\n".join(f"# {included[key]['title']}\n\n{included[key]['content']}" for key in included)

    workbook = Workbook()
    workbook.remove(workbook.active)
    register_specs = {
        "raid_register": ("RAID Register", ("Type", "Description", "Owner", "Due date", "Status", "Source")),
        "meeting_action_log": ("Meeting Action Log", ("Action", "Owner", "Due date", "Status", "Source")),
    }
    for key, (sheet_name, _) in register_specs.items():
        if key not in included:
            continue
        sheet = workbook.create_sheet(sheet_name[:31])
        content = str(included[key]["content"]).splitlines()
        rows = [line.strip().strip("|").split("|") for line in content if line.startswith("|")]
        for row in rows:
            values = [value.strip() for value in row]
            if values and all(set(value) <= {"-", " "} for value in values):
                continue
            sheet.append(values)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for column in sheet.columns:
            letter = column[0].column_letter
            sheet.column_dimensions[letter].width = min(60, max(14, max(len(str(cell.value or "")) for cell in column) + 2))
    for key, artifact in included.items():
        if key in register_specs:
            continue
        sheet = workbook.create_sheet(str(artifact["title"])[:31])
        for line in str(artifact["content"]).splitlines():
            sheet.append([line])
        sheet.column_dimensions["A"].width = 110
        for cell in sheet["A"]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    if not workbook.sheetnames:
        workbook.create_sheet("No approved outputs").append(["No outputs are available for export until approval."])
    xlsx_buffer = BytesIO()
    workbook.save(xlsx_buffer)

    presentation = Presentation()
    presentation.slide_width = Inches(13.333)
    presentation.slide_height = Inches(7.5)
    deck_content = str(included.get("delivery_deck_outline", {}).get("content", ""))
    slide_blocks = [block for block in deck_content.split("\n## ") if block.strip()]
    for index, block in enumerate(slide_blocks):
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        title = lines[0].lstrip("# ") if lines else f"Slide {index + 1}"
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = title[:100]
        body = slide.placeholders[1].text_frame
        body.clear()
        notes: list[str] = []
        for line in lines[1:]:
            if "speaker notes:" in line.lower():
                notes.append(line.split(":", 1)[1].strip())
            elif line.startswith("- "):
                paragraph = body.add_paragraph()
                paragraph.text = line[2:][:250]
                paragraph.level = 0
                paragraph.font.size = Pt(20)
        slide.notes_slide.notes_text_frame.text = "\n".join(notes) or "No speaker notes."
    if not slide_blocks:
        slide = presentation.slides.add_slide(presentation.slide_layouts[5])
        slide.shapes.title.text = "Delivery deck outline"
        slide.notes_slide.notes_text_frame.text = "No approved outline is available."
    pptx_buffer = BytesIO()
    presentation.save(pptx_buffer)
    return markdown, xlsx_buffer.getvalue(), pptx_buffer.getvalue()
