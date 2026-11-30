"""Data model for per-skill batch signals."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set


@dataclass
class SkillSignal:
    source_dir: str
    name: str
    description: str
    body: str
    frontmatter: Dict[str, str]
    headings: List[Dict[str, Any]]
    tokens: Set[str]
    domain: str
    category: str
    subcategory: str
    is_router: bool
    is_master_candidate: bool
    body_hash: str
    resource_counts: Dict[str, int] = field(default_factory=dict)
    canonical_path: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_dir": self.source_dir,
            "name": self.name,
            "description": self.description,
            "domain": self.domain,
            "category": self.category,
            "subcategory": self.subcategory,
            "is_router": self.is_router,
            "is_master_candidate": self.is_master_candidate,
            "body_lines": len(self.body.splitlines()),
            "body_chars": len(self.body),
            "resource_counts": self.resource_counts,
            "canonical_path": self.canonical_path,
        }
