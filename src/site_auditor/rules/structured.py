"""Structured data: JSON-LD parse errors and the schema.org types a page declares."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from ..models import Issue, Page, Severity
from .base import AuditContext, Rule, register


def _collect_types(node: Any, found: list[str]) -> None:
    if isinstance(node, list):
        for item in node:
            _collect_types(item, found)
    elif isinstance(node, dict):
        kind = node.get("@type")
        for name in kind if isinstance(kind, list) else [kind]:
            if isinstance(name, str) and name not in found:
                found.append(name)
        for key, value in node.items():
            if key != "@type":
                _collect_types(value, found)


def parse_jsonld(page: Page) -> tuple[list[str], list[str]]:
    """Return (schema types found, parse error messages) for a page."""
    types: list[str] = []
    errors: list[str] = []
    for index, block in enumerate(page.jsonld_blocks, start=1):
        try:
            data = json.loads(block)
        except json.JSONDecodeError as exc:
            errors.append(f"block {index}: {exc.msg} (line {exc.lineno}, column {exc.colno})")
            continue
        _collect_types(data, types)
    return types, errors


@register
class JsonLdInvalid(Rule):
    id = "schema.jsonld-invalid"
    severity = Severity.ERROR
    message = "JSON-LD block cannot be parsed"
    category = "structured-data"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        _types, errors = parse_jsonld(page)
        for error in errors:
            yield self.issue(page.url, error)


@register
class JsonLdMissing(Rule):
    id = "schema.none"
    severity = Severity.INFO
    message = "No structured data (JSON-LD) found"
    category = "structured-data"

    def check_page(self, page: Page, ctx: AuditContext) -> Iterable[Issue]:
        if not page.jsonld_blocks:
            yield self.issue(page.url)
