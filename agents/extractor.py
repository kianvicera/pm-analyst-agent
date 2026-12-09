from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from agents.governance import redact_sensitive_data


CATEGORIES = ("milestones", "risks", "issues", "actions", "dependencies", "decisions", "assumptions")
OUTPUT_SHAPE = {
    "project_summary": "",
    "milestones": [],
    "risks": [],
    "issues": [],
    "actions": [],
    "dependencies": [],
    "decisions": [],
    "assumptions": [],
}

RULES = {
    "milestones": re.compile(r"\b(milestone|target(?:ed)? date|go[- ]live|launch|UAT\s+(?:is\s+)?(?:targeted|planned|scheduled)|pilot|cutover|complete by)\b", re.I),
    "risks": re.compile(r"\b(risk|may delay|might delay|could delay|at risk|potential(?:ly)?|contingency)\b", re.I),
    "issues": re.compile(r"\b(issue|blocked|blocker|defect|incident|is delayed|has slipped)\b", re.I),
    "actions": re.compile(r"\b(action|follow[- ]?up|will (?:send|share|deliver|complete|confirm|review|provide)|to do|owner:)\b", re.I),
    "dependencies": re.compile(r"\b(depend(?:s|ent|ency)? on|prerequisite|awaiting|pending approval|approval pending|blocked by)\b", re.I),
    "decisions": re.compile(r"\b(decision|decided|approved|agreed|will proceed|selected|signed off)\b", re.I),
    "assumptions": re.compile(r"\b(assum(?:e|ing|ption)|tentative|provisional|subject to)\b", re.I),
}
OWNER = re.compile(r"\b(?:owner|assigned to|responsible)\s*[:=-]\s*([^,;.]+)", re.I)
DATE = re.compile(r"\b(?:20\d{2}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]20\d{2}|(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{1,2}(?:,\s*20\d{2})?)\b", re.I)
LABELED_DATE = re.compile(r"\b(?:target(?:ed)? date|due date)\s*[:=-]?\s*(" + DATE.pattern + r")", re.I)
SPEAKER = re.compile(r"^([A-Z][A-Za-z.' -]+):\s+")
NON_SPEAKER_LABELS = {"action", "assumption", "decision", "dependency", "issue", "milestone", "risk", "status"}
STATUS_PATTERNS = (
    re.compile(r"\bin progress\b", re.I),
    re.compile(r"\bat risk\b", re.I),
    re.compile(r"\bnot started\b", re.I),
    re.compile(r"\bblocked\b", re.I),
    re.compile(r"\b(?:complete|completed|done)\b", re.I),
    re.compile(r"\b(?:approved|pending|open)\b", re.I),
)


def _sentences(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.strip().lstrip("-*• \t")
        if not line:
            continue
        pieces = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", line)
        for piece in pieces:
            piece = piece.strip()
            if not piece:
                continue
            if re.match(r"^(?:owner|assigned to|responsible|target date|due date|status)\s*[:=-]", piece, re.I) and lines:
                lines[-1] += " " + piece
            else:
                lines.append(piece)
    return lines


def _source_summary(documents: list[dict[str, str]]) -> str:
    summary_lines: list[str] = []
    for document in documents:
        lines = [line.strip() for line in document["content"].splitlines() if line.strip()]
        selected = [
            line for line in lines
            if re.match(r"^(?:#+\s*)?(?:project objective|objective|purpose|project summary|in scope|out of scope)\s*:", line, re.I)
        ]
        if not selected and lines:
            selected = [lines[0]]
        summary_lines.extend(selected[:5])
    return "\n".join(summary_lines[:12]) or "No source text provided."


def extract_locally(documents: list[dict[str, str]]) -> dict[str, Any]:
    result: dict[str, Any] = {**OUTPUT_SHAPE, "milestones": [], "risks": [], "issues": [], "actions": [], "dependencies": [], "decisions": [], "assumptions": []}
    seen: set[tuple[str, str]] = set()
    for document in documents:
        content = document["content"]
        for sentence in _sentences(content):
            for category, cue in RULES.items():
                if not cue.search(sentence):
                    continue
                if category == "milestones" and re.match(r"^(?:in|out of) scope\s*:", sentence, re.I):
                    continue
                fingerprint = (category, sentence.casefold())
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
                owner_match = OWNER.search(sentence)
                speaker_match = SPEAKER.match(sentence)
                speaker = speaker_match.group(1).strip() if speaker_match else ""
                if speaker.casefold() in NON_SPEAKER_LABELS:
                    speaker = ""
                if category != "actions" or not re.search(r"\bI(?:'ll| will| am responsible)\b", sentence, re.I):
                    speaker = ""
                labeled_date = LABELED_DATE.search(sentence)
                date_match = DATE.search(sentence)
                status_match = next((pattern.search(sentence) for pattern in STATUS_PATTERNS if pattern.search(sentence)), None)
                title = re.sub(r"\s+", " ", sentence).strip()
                result[category].append({
                    "title": title[:180],
                    "description": title,
                    "owner": owner_match.group(1).strip() if owner_match else speaker or "Unassigned",
                    "due_date": labeled_date.group(1) if labeled_date else date_match.group(0) if date_match else "Not stated",
                    "status": status_match.group(0).capitalize() if status_match else "Not stated",
                    "source": document["filename"],
                    "evidence": sentence,
                })
    result["project_summary"] = _source_summary(documents)
    return result


def _azure_client() -> tuple[Any, str] | None:
    names = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_API_VERSION", "AZURE_OPENAI_DEPLOYMENT")
    configured = [bool(os.getenv(name)) for name in names]
    if not any(configured):
        return None
    if not all(configured):
        missing = [name for name, exists in zip(names, configured) if not exists]
        raise RuntimeError(f"Incomplete Azure OpenAI configuration. Set: {', '.join(missing)}")
    from openai import AzureOpenAI

    return AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.environ["AZURE_OPENAI_API_VERSION"],
    ), os.environ["AZURE_OPENAI_DEPLOYMENT"]


def extract_with_azure(documents: list[dict[str, str]]) -> dict[str, Any]:
    configured = _azure_client()
    if configured is None:
        return extract_locally(documents)
    client, deployment = configured
    system_prompt = (Path(__file__).parent.parent / "prompts" / "extractor_system.txt").read_text(encoding="utf-8")
    safe_documents = []
    for document in documents:
        content, _ = redact_sensitive_data(document["content"])
        safe_documents.append({"filename": document["filename"], "category": document["category"], "content": content})
    response = client.chat.completions.create(
        model=deployment,
        temperature=0,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": system_prompt,
            },
            {
                "role": "user",
                "content": json.dumps({"sources": safe_documents, "required_shape": OUTPUT_SHAPE}, ensure_ascii=False),
            },
        ],
    )
    content = response.choices[0].message.content
    if not content:
        raise RuntimeError("Azure OpenAI returned an empty extraction response.")
    parsed = json.loads(content)
    return _validate_extraction(parsed, safe_documents)


def _validate_extraction(value: dict[str, Any], documents: list[dict[str, str]]) -> dict[str, Any]:
    sources = {document["filename"]: document["content"] for document in documents}
    result: dict[str, Any] = {"project_summary": _source_summary(documents)}
    for category in CATEGORIES:
        items = value.get(category, [])
        if not isinstance(items, list):
            raise ValueError(f"Azure extraction field '{category}' must be a list.")
        valid_items = []
        for item in items:
            if not isinstance(item, dict):
                raise ValueError(f"Azure extraction contains an invalid {category} item.")
            cleaned = {field: str(item.get(field, "")) for field in ("title", "description", "owner", "due_date", "status", "source", "evidence")}
            if cleaned["source"] not in sources or not cleaned["evidence"] or cleaned["evidence"] not in sources.get(cleaned["source"], ""):
                raise ValueError(f"Azure extraction returned unsupported evidence in '{category}'.")
            valid_items.append(cleaned)
        result[category] = valid_items
    return result
