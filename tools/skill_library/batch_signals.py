"""Full-batch signals and relationship clustering for the Librarian planner."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .batch_domains import COHESIVE_DOMAINS, DOMAIN_RULES, classify_domain, expanded_tokens
from .batch_models import SkillSignal
from .frontmatter import parse_frontmatter
from .intake import compute_dice_similarity


def _body(content: str) -> str:
    lines = content.splitlines()
    if not lines or lines[0].strip() != "---":
        return content
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return "\n".join(lines[index + 1 :])
    return ""


def _normalized_body_hash(body: str) -> str:
    normalized = re.sub(r"\s+", " ", body.strip())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def build_library_index(library: Optional[Path]) -> Dict[str, str]:
    if library is None or not library.exists():
        return {}
    by_name: Dict[str, List[str]] = {}
    for path in sorted(library.rglob("SKILL.md")):
        frontmatter = parse_frontmatter(path.read_text(encoding="utf-8")) or {}
        name = frontmatter.get("name") or path.parent.name
        by_name.setdefault(name, []).append(path.parent.relative_to(library).as_posix())
        by_name.setdefault(path.parent.name, []).append(path.parent.relative_to(library).as_posix())
    return {name: paths[0] for name, paths in by_name.items() if len(set(paths)) == 1}


def build_skill_signals(
    inventory: Dict[str, Any],
    intake: Path,
    library: Optional[Path] = None,
) -> List[SkillSignal]:
    library_index = build_library_index(library)
    resources: Dict[str, Counter] = {}
    skill_records: Dict[str, Dict[str, Any]] = {}
    for record in inventory["files"]:
        owner = record.get("source_skill")
        if owner and record["kind"] == "skill":
            skill_records[owner] = record
        elif owner:
            resources.setdefault(owner, Counter())[record["kind"]] += 1

    signals: List[SkillSignal] = []
    for skill in inventory["skills"]:
        content = (intake / skill["skill_md"]).read_text(encoding="utf-8")
        frontmatter = parse_frontmatter(content) or {}
        body = _body(content)
        record = skill_records.get(skill["source_dir"], {})
        headings = [item["text"] for item in record.get("headings", [])]
        name_domain, _, _ = classify_domain(skill["name"], "", [], "")
        if name_domain != "general":
            domain = name_domain
            category = DOMAIN_RULES[domain]["category"]
            subcategory = DOMAIN_RULES[domain]["subcategory"]
        else:
            domain, category, subcategory = classify_domain(
                skill["source_dir"] + " " + skill["name"], skill["description"], headings, body,
            )
        links = record.get("links", [])
        is_router = "router" in frontmatter.get("type", "").lower() or (
            len(links) >= 8 and "skills index" in body.lower()
        )
        is_master_candidate = is_router or "workflow bundle" in body.lower() or (
            "workflow" in skill["description"].lower() and body.lower().count("phase") >= 3
        )
        canonical_path = library_index.get(skill["name"]) or library_index.get(Path(skill["source_dir"]).name)
        signals.append(
            SkillSignal(
                source_dir=skill["source_dir"],
                name=skill["name"],
                description=skill["description"],
                body=body,
                frontmatter=frontmatter,
                headings=record.get("headings", []),
                tokens=expanded_tokens(skill["name"] + " " + skill["description"] + " " + body),
                domain=domain,
                category=category,
                subcategory=subcategory,
                is_router=is_router,
                is_master_candidate=is_master_candidate,
                body_hash=_normalized_body_hash(body),
                resource_counts=dict(resources.get(skill["source_dir"], {})),
                canonical_path=canonical_path,
            )
        )
    return sorted(signals, key=lambda signal: signal.source_dir)


def relationship(left: SkillSignal, right: SkillSignal) -> Dict[str, Any]:
    similarity = compute_dice_similarity(left.tokens, right.tokens)
    shared = sorted(left.tokens & right.tokens)
    if left.body_hash == right.body_hash:
        kind = "EXACT_DUPLICATE"
        similarity = 1.0
    elif similarity >= 0.72:
        kind = "SEMANTIC_DUPLICATE"
    elif similarity >= 0.35:
        kind = "OVERLAP"
    elif left.domain == right.domain and len(shared) >= 2:
        kind = "COMPLEMENT"
    else:
        kind = "UNRELATED"
    return {
        "source": left.source_dir,
        "target": right.source_dir,
        "relationship": kind,
        "similarity": round(similarity, 4),
        "shared_terms": shared[:12],
    }


def cluster_signals(signals: List[SkillSignal]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    parents = list(range(len(signals)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root = find(left)
        right_root = find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    edges: List[Dict[str, Any]] = []
    domain_members: Dict[str, List[int]] = {}
    for index, signal in enumerate(signals):
        if signal.domain in COHESIVE_DOMAINS:
            domain_members.setdefault(signal.domain, []).append(index)
    for indices in domain_members.values():
        for index in indices[1:]:
            union(indices[0], index)

    for left_index, left in enumerate(signals):
        for right_index in range(left_index + 1, len(signals)):
            right = signals[right_index]
            edge = relationship(left, right)
            if edge["relationship"] == "UNRELATED":
                continue
            edges.append(edge)
            if left.domain == right.domain:
                union(left_index, right_index)

    grouped: Dict[int, List[SkillSignal]] = {}
    for index, signal in enumerate(signals):
        grouped.setdefault(find(index), []).append(signal)

    clusters: List[Dict[str, Any]] = []
    for members in grouped.values():
        members = sorted(members, key=lambda signal: signal.source_dir)
        domains = sorted({member.domain for member in members})
        clusters.append({
            "domain": domains[0] if len(domains) == 1 else "mixed",
            "domains": domains,
            "members": [member.source_dir for member in members],
        })
    clusters.sort(key=lambda cluster: cluster["members"][0])
    for index, cluster in enumerate(clusters, start=1):
        cluster["id"] = f"cluster-{index:03d}"
    return clusters, edges
