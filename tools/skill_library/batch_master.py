"""Deterministic master and reference writing for batch apply."""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .frontmatter import parse_frontmatter
from .librarian_ai import render_frontmatter


def split_content(content: str) -> Tuple[Dict[str, str], str]:
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", content, re.DOTALL)
    if not match:
        return {}, content
    frontmatter = parse_frontmatter("---\n" + match.group(1) + "\n---\n") or {}
    return frontmatter, match.group(2)


def _normalized_hash(body: str) -> str:
    return hashlib.sha256(re.sub(r"\s+", " ", body.strip()).encode("utf-8")).hexdigest()


def write_reference(source: Path, destination: Path, entry: Dict[str, Any]) -> None:
    _, body = split_content(source.read_text(encoding="utf-8"))
    provenance = f"<!-- source: {entry['source']} sha256: {entry['sha256']} -->"
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(f"{provenance}\n\n{body.strip()}\n", encoding="utf-8")


def write_master(
    entries: List[Dict[str, Any]],
    intake: Path,
    destination: Path,
    domain: str,
    library: Path,
    reference_entries: List[Dict[str, Any]],
) -> Dict[str, Any]:
    sources: List[Tuple[Path, Dict[str, str], str]] = []
    for entry in entries:
        source = intake / entry["source"]
        frontmatter, body = split_content(source.read_text(encoding="utf-8"))
        sources.append((source, frontmatter, body))
    sources.sort(key=lambda item: item[0].as_posix())
    primary_source, primary_frontmatter, primary_body = sources[0]
    master_name = destination.parent.name
    relative_destination = destination.relative_to(library)
    category = relative_destination.parts[0]
    subcategory = "/".join(relative_destination.parts[1:-2])
    description = primary_frontmatter.get("description") or f"Consolidated {domain} skill router."
    metadata = {
        "role": "workflow",
        "applications": [],
        "keywords": [domain] if domain else [],
        "tags": [domain] if domain else [],
        "depends_on": [],
        "composed_of": [],
        "extends": None,
        "adapts": None,
        "aliased_to": None,
        "execution_provider": {"default": "prompt_template", "supported": []},
        "risk": "low",
        "side_effects": "read-only",
    }
    frontmatter = render_frontmatter(
        master_name,
        description,
        metadata,
        f"{category}:{master_name}",
        license_id=primary_frontmatter.get("license", "MIT"),
    )
    sections = [primary_body.strip()]
    seen = {_normalized_hash(primary_body)}
    for source, source_frontmatter, body in sources[1:]:
        body_hash = _normalized_hash(body)
        if body_hash in seen:
            continue
        seen.add(body_hash)
        name = source_frontmatter.get("name") or source.parent.name
        sections.append(f"## Consolidated Source: {name}\n\n{body.strip()}")
    if reference_entries:
        reference_lines = ["## Bundled references", ""]
        for entry in sorted(reference_entries, key=lambda item: item["destination"]):
            target = library / entry["destination"]
            link = Path(os.path.relpath(target, destination.parent)).as_posix()
            label = Path(link).stem.replace("-", " ").title()
            reference_lines.append(f"- [{label}]({link})")
        sections.append("\n".join(reference_lines))
    provenance = ["## Source provenance", ""]
    provenance.extend(f"- `{entry['source']}` ({entry['sha256']})" for entry in entries)
    sections.append("\n".join(provenance))
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(frontmatter + "\n" + "\n\n".join(sections) + "\n", encoding="utf-8")
    return {
        "name": master_name,
        "description": description,
        "role": "workflow",
        "category": category,
        "subcategory": subcategory,
        "source": str(primary_source),
        "canonical_path": relative_destination.parent.as_posix(),
    }
