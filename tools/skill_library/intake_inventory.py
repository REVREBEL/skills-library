"""Deterministic, read-only inventory for Librarian intake batches."""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .frontmatter import parse_frontmatter, validate_frontmatter


class InventoryError(ValueError):
    pass


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_ignored_metadata(path: Path) -> bool:
    return path.name == ".DS_Store" or path.name.startswith("._") or "__MACOSX" in path.parts


def _reject_symlinks(root: Path) -> None:
    if root.is_symlink():
        raise InventoryError(f"Symlinks are not allowed in intake packages: {root}")
    for current, directories, files in os.walk(root, followlinks=False):
        for name in directories + files:
            path = Path(current) / name
            if path.is_symlink():
                raise InventoryError(f"Symlinks are not allowed in intake packages: {path}")


def _classify_file(relative: Path) -> str:
    parts = relative.parts
    if relative.name == "SKILL.md":
        return "skill"
    if "references" in parts:
        return "reference"
    if "scripts" in parts:
        return "script"
    if "assets" in parts:
        return "asset"
    if "data" in parts:
        return "dataset"
    if "agents" in parts:
        return "agent_manifest"
    return "other"


def _split_body(content: str) -> str:
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return content
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[index + 1 :])
    return ""


def _headings(body: str) -> List[Dict[str, Any]]:
    return [
        {"level": len(match.group(1)), "text": match.group(2).strip()}
        for line in body.splitlines()
        if (match := re.match(r"^(#{1,6})\s+(.+)$", line))
    ]


def _links(text: str) -> List[str]:
    return [match.group(1).strip() for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)", text)]


def build_inventory(intake: Path) -> Dict[str, Any]:
    intake = Path(intake)
    if intake.is_symlink():
        raise InventoryError(f"Symlinks are not allowed in intake packages: {intake}")
    intake = intake.resolve()
    if not intake.is_dir():
        raise InventoryError(f"Intake directory does not exist: {intake}")
    _reject_symlinks(intake)

    skill_files = sorted(intake.rglob("SKILL.md"))
    skill_dirs = {path.parent.resolve() for path in skill_files}
    skills: List[Dict[str, Any]] = []
    files: List[Dict[str, Any]] = []
    excluded: List[str] = []
    by_kind: Dict[str, int] = {}

    for path in sorted(p for p in intake.rglob("*") if p.is_file()):
        relative = path.relative_to(intake)
        if _is_ignored_metadata(relative):
            excluded.append(relative.as_posix())
            continue
        if path.is_symlink():
            raise InventoryError(f"Symlinks are not allowed in intake packages: {path}")

        owners = [parent for parent in skill_dirs if parent == path.parent or parent in path.parents]
        owner = max(owners, key=lambda parent: len(parent.parts)) if owners else None
        kind = _classify_file(relative)
        by_kind[kind] = by_kind.get(kind, 0) + 1
        source_skill = (
            owner.relative_to(intake).as_posix()
            if owner
            else (relative.parts[0] if len(relative.parts) > 1 else ".")
        )
        record: Dict[str, Any] = {
            "path": relative.as_posix(),
            "sha256": _sha256(path),
            "size": path.stat().st_size,
            "kind": kind,
            "source_skill": source_skill,
        }

        if kind == "skill":
            content = path.read_text(encoding="utf-8")
            frontmatter = parse_frontmatter(content)
            errors, warnings = validate_frontmatter(frontmatter)
            body = _split_body(content)
            name = (frontmatter or {}).get("name") or path.parent.name
            record.update(
                {
                    "name": name,
                    "frontmatter": frontmatter,
                    "validation": {"errors": errors, "warnings": warnings},
                    "body_lines": len(body.splitlines()),
                    "body_chars": len(body),
                    "headings": _headings(body),
                    "links": _links(content),
                }
            )
            skills.append(
                {
                    "name": name,
                    "source_dir": path.parent.relative_to(intake).as_posix(),
                    "skill_md": relative.as_posix(),
                    "description": (frontmatter or {}).get("description", ""),
                    "validation": {"errors": errors, "warnings": warnings},
                    "body_lines": len(body.splitlines()),
                    "body_chars": len(body),
                }
            )
        files.append(record)

    if not files:
        raise InventoryError(f"No substantive files found in {intake}")

    return {
        "version": "1.0",
        "intake": str(intake),
        "summary": {
            "skills": len(skills),
            "files": len(files),
            "bytes": sum(record["size"] for record in files),
            "by_kind": dict(sorted(by_kind.items())),
            "excluded_metadata_files": len(excluded),
        },
        "skills": skills,
        "files": files,
        "excluded_files": excluded,
    }


def _load_manifest(library: Optional[Path]) -> Dict[str, Any]:
    if library is None:
        return {}
    manifest_path = library / "runtime-manifest.json"
    if not manifest_path.exists():
        return {}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise InventoryError(f"Could not read runtime manifest: {error}") from error
    if not isinstance(payload, dict) or not isinstance(payload.get("skills", {}), dict):
        raise InventoryError("Runtime manifest must contain a skills object")
    return payload.get("skills", {})


def render_submitted_vs_returned(inventory: Dict[str, Any], library: Optional[Path]) -> str:
    manifest = _load_manifest(library)
    by_source = {
        str(Path(entry["source"]).resolve()): entry
        for entry in manifest.values()
        if isinstance(entry, dict) and entry.get("source")
    }
    lines = ["SUBMITTED -> RETURNED", ""]
    for skill in inventory["skills"]:
        source = (Path(inventory["intake"]) / skill["source_dir"]).resolve()
        entry = by_source.get(str(source))
        destination = entry.get("canonical_path") if entry else None
        lines.append(f"{skill['name']} -> {destination or '(none)'}")
    return "\n".join(lines) + "\n"


def validate_output_dir(intake: Path, output_dir: Path, filenames: Tuple[str, ...] = ()) -> Path:
    intake = intake.resolve()
    output_dir = output_dir.resolve()
    if output_dir == intake or intake in output_dir.parents:
        raise InventoryError("Output directory must be outside the intake tree")
    for name in ("intake-inventory.json", "submitted-vs-returned.txt", *filenames):
        if (output_dir / name).is_symlink():
            raise InventoryError(f"Refusing to write through symlinked output file: {output_dir / name}")
    return output_dir


def _validate_output_dir(intake: Path, output_dir: Path) -> Path:
    return validate_output_dir(intake, output_dir)


def write_inventory_artifacts(
    intake: Path,
    output_dir: Path,
    library: Optional[Path] = None,
) -> Tuple[Dict[str, Any], str]:
    output_dir = _validate_output_dir(intake, output_dir)
    inventory = build_inventory(intake)
    mapping = render_submitted_vs_returned(inventory, library)
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "intake-inventory.json").write_text(
        json.dumps(inventory, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    (output_dir / "submitted-vs-returned.txt").write_text(mapping, encoding="utf-8")
    return inventory, mapping
