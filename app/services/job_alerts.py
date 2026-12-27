"""Identify explicit hiring questions and extract roles from matching subjects."""
import re


def hiring_company(question: str) -> str | None:
    match = re.fullmatch(
        r"(?:what|which)\s+(?:positions?|roles?|jobs?)\s+is\s+(.+?)\s+hiring(?:\s+for)?[?.!]*",
        question.strip(), re.IGNORECASE,
    )
    return match[1].strip() if match else None


def advertised_role(subject: str, company: str) -> str | None:
    match = re.fullmatch(
        re.escape(company) + r" is hiring (?:(?:an?|the) )?(.+)", subject, re.IGNORECASE,
    )
    return match[1].strip() if match else None
