"""Shared, conservative conversions for the two JSONL readers."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone


def safe(value, fallback=""):
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._:/@-]{1,100}", value):
        return value
    return fallback


_PRIVATE = re.compile(
    r"(?i)https?://|\b(?:bearer\s+\S+|(?:password|api[_-]?key|secret|token)\s*[:=]\s*\S+"
    r"|(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)[\w-]{8,})|[A-Za-z0-9_+/=-]{40,}"
)


def clean_title(value):
    """Accept short display names separately from ASCII identifiers and model names."""
    if not isinstance(value, str) or len(value) > 512:
        return ""
    text = " ".join(value.split())
    text = "".join(c for c in text if unicodedata.category(c) not in {"Cc", "Cs", "Cf"})
    text = unicodedata.normalize("NFC", " ".join(text.split()))
    if _PRIVATE.search(text) or re.fullmatch(r"(?i)[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", text):
        return ""
    return text if len(text) <= 160 else text[:159].rstrip() + "…"


def timestamp(value):
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return round(value * 1000 if value < 10**11 else value)
        if isinstance(value, str):
            date = datetime.fromisoformat(value)
            if date.tzinfo is None:
                date = date.replace(tzinfo=timezone.utc)
            return round(date.timestamp() * 1000)
    except (OverflowError, ValueError, OSError):
        pass
    return None
