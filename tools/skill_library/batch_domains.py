"""Domain signals used by the adaptive batch planner."""

from __future__ import annotations

import re
from collections import Counter
from typing import Any, Dict, Iterable, Set, Tuple

from .intake import tokenize


DOMAIN_RULES: Dict[str, Dict[str, Any]] = {    "database": {
        "keywords": {"database", "databases", "sql", "schema", "postgres", "postgresql", "sqlite", "mysql", "mongodb", "nosql", "query", "index", "migration", "orm"},
        "category": "data-and-ai",
        "subcategory": "",
        "master": "databases",
    },
    "ui-ux": {
        "keywords": {"ui", "ux", "interface", "interaction", "accessibility", "usability", "heuristic", "navigation", "onboarding", "gesture", "form", "wireframe", "persona", "survey"},
        "category": "design-and-experience",
        "subcategory": "ui-ux",
        "master": "ui-ux",
    },
    "brand": {
        "keywords": {"brand", "branding", "identity", "archetype", "brandkit", "logo"},
        "category": "design-and-experience",
        "subcategory": "design-systems",
        "master": "brand",
    },
    "styleseed": {
        "keywords": {"styleseed", "style-seed", "ui-setup", "ui-tokens", "ui-component", "ui-pattern", "ui-page", "ui-lint", "ui-review", "ui-update"},
        "category": "design-and-experience",
        "subcategory": "design-systems",
        "master": "styleseed",
    },
    "document": {
        "keywords": {"docx", "document", "documents", "word", "ooxml", "pdf", "spreadsheet", "xlsx"},
        "category": "content-and-documentation",
        "subcategory": "technical-writing",
        "master": "document-engineering",
    },
    "presentation": {
        "keywords": {"presentation", "presentations", "pptx", "powerpoint", "pitch", "deck", "slides"},
        "category": "content-and-documentation",
        "subcategory": "presentations",
        "master": "presentation-design",
    },
    "travel": {
        "keywords": {"travel", "trip", "itinerary", "destination", "tourism"},
        "category": "business-and-operations",
        "subcategory": "strategy",
        "master": "travel",
    },
    "analytics": {
        "keywords": {"analytics", "business", "revenue", "sales", "metrics", "dashboard", "reporting"},
        "category": "data-and-ai",
        "subcategory": "analytics",
        "master": "business-analytics",
    },
    "webflow": {
        "keywords": {"webflow", "designer", "cms", "collection"},
        "category": "development",
        "subcategory": "frontend",
        "master": "webflow",
    },
    "design-system": {
        "keywords": {"token", "tokens", "theme", "theming", "typography", "color", "colour", "spacing", "component", "components", "design-system"},
        "category": "design-and-experience",
        "subcategory": "design-systems",
        "master": "design-system",
    },
    "development": {
        "keywords": {"frontend", "backend", "api", "react", "vue", "svelte", "next", "nuxt", "typescript", "javascript", "python", "code", "software"},
        "category": "development",
        "subcategory": "fullstack",
        "master": "development",
    },
}


COHESIVE_DOMAINS = {
    "database",
    "ui-ux",
    "brand",
    "styleseed",
    "document",
    "presentation",
    "analytics",
    "design-system",
    "webflow",
}


def expanded_tokens(text: str) -> Set[str]:
    tokens = set(tokenize(text))
    for token in list(tokens):
        tokens.update(part for part in re.split(r"[-_]", token) if len(part) >= 2)
    return tokens


def classify_domain(
    name: str,
    description: str,
    headings: Iterable[str],
    body: str,
) -> Tuple[str, str, str]:
    weighted = Counter()
    primary = Counter()
    for token in expanded_tokens(name):
        weighted[token] += 8
        primary[token] += 8
    for token in expanded_tokens(description):
        weighted[token] += 4
        primary[token] += 4
    for heading in headings:
        for token in expanded_tokens(heading):
            weighted[token] += 2
            primary[token] += 2
    for token in expanded_tokens(body):
        weighted[token] += 1

    best_domain = "general"
    best_score = 0.0
    name_lower = name.lower()
    for domain, rule in DOMAIN_RULES.items():
        primary_score = sum(primary[token] for token in rule["keywords"])
        primary_score += sum(
            8 for keyword in rule["keywords"]
            if len(keyword) > 3 and keyword in name_lower
        )
        if primary_score == 0:
            continue
        score = primary_score + 0.25 * sum(weighted[token] for token in rule["keywords"])
        if score > best_score:
            best_domain = domain
            best_score = score
    if best_domain == "general":
        return "general", "workflow-and-automation", "tool-integration"
    rule = DOMAIN_RULES[best_domain]
    return best_domain, rule["category"], rule["subcategory"]
