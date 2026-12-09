from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SensitivePattern:
    label: str
    pattern: re.Pattern[str]
    replacement: str


SENSITIVE_PATTERNS = (
    SensitivePattern("email addresses", re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I), "[REDACTED EMAIL]"),
    SensitivePattern("SSNs", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED SSN]"),
    SensitivePattern(
        "phone numbers",
        re.compile(r"(?<!\w)(?!\d{4}[-/]\d{1,2}[-/]\d{1,2}\b)(?!\d{1,2}[-/]\d{1,2}[-/]\d{4}\b)(?:\+?\d[\d().\-\s]{7,}\d)(?!\w)"),
        "[REDACTED PHONE]",
    ),
    SensitivePattern("credential-like strings", re.compile(r"(?i)\b(?:api[_ -]?key|password|secret|token)\s*[:=]\s*\S+"), "[REDACTED CREDENTIAL]"),
)


def redact_sensitive_data(text: str) -> tuple[str, list[str]]:
    redacted = text
    findings: list[str] = []
    for sensitive in SENSITIVE_PATTERNS:
        redacted, count = sensitive.pattern.subn(sensitive.replacement, redacted)
        if count:
            findings.append(sensitive.label)
    return redacted, findings


def run_governance_review(
    documents: list[dict[str, str]], extraction: dict[str, Any]
) -> dict[str, Any]:
    categories = ("milestones", "risks", "issues", "actions", "dependencies", "decisions", "assumptions")
    missing_assumptions = not extraction.get("assumptions")
    invalid_claims: list[str] = []
    evidence_sources = {doc["filename"]: doc["content"] for doc in documents}
    for category in categories:
        for item in extraction.get(category, []):
            source = str(item.get("source", ""))
            evidence = str(item.get("evidence", ""))
            if not evidence or source not in evidence_sources or evidence not in evidence_sources[source]:
                invalid_claims.append(f"{category}: {item.get('title', item.get('description', 'unnamed item'))}")
    for excerpt in str(extraction.get("project_summary", "")).splitlines():
        if excerpt and not any(excerpt in content for content in evidence_sources.values()):
            invalid_claims.append("project summary: unsupported source excerpt")

    sensitive_labels = sorted({
        label for document in documents
        for _, labels in [redact_sensitive_data(document["content"])]
        for label in labels
    })
    checks = [
        {
            "name": "Assumptions",
            "status": "warning" if missing_assumptions else "pass",
            "message": "No explicit assumptions were found; validate scope, dates, and resourcing." if missing_assumptions
            else f"{len(extraction['assumptions'])} explicit assumption(s) captured.",
        },
        {
            "name": "Evidence support",
            "status": "fail" if invalid_claims else "pass",
            "message": f"{len(invalid_claims)} extracted claim(s) lack verifiable source evidence." if invalid_claims
            else "Every extracted item is linked to a source excerpt.",
            "details": invalid_claims,
        },
        {
            "name": "Sensitive data",
            "status": "warning" if sensitive_labels else "pass",
            "message": "Sensitive data patterns detected; matching text is redacted before Azure OpenAI processing."
            if sensitive_labels else "No configured sensitive-data patterns detected.",
            "details": sensitive_labels,
        },
    ]
    overall = "attention_required" if any(check["status"] in {"warning", "fail"} for check in checks) else "clear"
    return {"overall_status": overall, "checks": checks}
