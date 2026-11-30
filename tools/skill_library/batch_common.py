"""Shared path helpers for batch planning."""

from __future__ import annotations

import re


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", value.lower()).strip("-")
    return slug or "skill"


def join_parts(*parts: str) -> str:
    return "/".join(part.strip("/") for part in parts if part and part.strip("/"))
