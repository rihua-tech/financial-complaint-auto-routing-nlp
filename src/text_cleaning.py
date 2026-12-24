"""Frozen cleaning for nonmissing strings from Notebook 02."""

import re

URL_PATTERN = re.compile(r"https?://\S+|www\.\S+", flags=re.IGNORECASE)
WHITESPACE_PATTERN = re.compile(r"\s+")


def clean_complaint_text(text: str) -> str:
    """Leave punctuation and case intact for the fitted vectorizer."""
    text = URL_PATTERN.sub(" ", text)
    return WHITESPACE_PATTERN.sub(" ", text).strip()
