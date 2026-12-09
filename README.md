# PM Delivery Governance Agent

A Streamlit application for evidence-linked project planning, delivery governance, persistent project memory, and approval-controlled communications. It uses LangGraph for the Planner → Extractor → Governance Reviewer → Artifact Generator → Human Approval workflow, SQLite for project memory, and Azure OpenAI for optional structured extraction.

## Features

- Upload `.txt`, `.md`, `.csv`, `.json`, `.docx`, text-based `.pdf`, and `.xlsx` source files.
- Plan the analysis before extracting facts; reuse project-level history stored in SQLite.
- Extract milestones, risks, issues, dependencies, actions, decisions, and assumptions with source excerpts, owner, due date, and status.
- Run governance checks for missing assumptions, unsupported evidence, and sensitive-data patterns.
- Create a charter summary, RAID register, meeting action log, weekly report, escalation email, steering update, and delivery-deck outline with speaker notes.
- Require a named human reviewer to approve stakeholder-facing artifacts before they appear in downloads. Pending or rejected communications are excluded from Markdown, Excel, and PowerPoint exports.
- Use local evidence-linked extraction when Azure OpenAI is not configured. If Azure configuration is partial or a configured request fails, the error is surfaced; the application does not silently switch modes.

## Setup

Use Python 3.10 or later:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set the four `AZURE_OPENAI_*` values in your environment (or load them from a local `.env` using your preferred secrets manager). Do not commit credentials. Without Azure credentials the local extraction mode is available.

Start the app:

```powershell
streamlit run app.py
```

By default, the SQLite database is `data/pm_governance.sqlite3`. Set `PM_AGENT_DB` to use a different local database path. Uploaded documents and run history persist in that database.

## Workflow and safety

Documents are parsed locally. Sensitive-data patterns (email addresses, phone numbers, SSNs, and credential-like values) are redacted before model processing; governance findings describe categories without echoing matched values. Extraction output must cite a verbatim excerpt from the named redacted source. Stakeholder-facing artifacts remain drafts until a reviewer enters their name and approves each artifact. Approval is an audit record, not an external send action.

Extraction is deliberately evidence-first: missing owners, dates, status, or assumptions are reported as unknown rather than invented. Governance checks are heuristics and require human validation; they are not a substitute for privacy, legal, security, or delivery review.

## Tests

```powershell
python -m unittest discover -s tests -v
```

Sample notes, transcript, and status data are in `data/sample_data/`.
