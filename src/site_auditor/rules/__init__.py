"""Built-in rules plus third-party rules exposed via the ``site_auditor.rules`` entry point."""

from __future__ import annotations

from importlib.metadata import entry_points

from . import links, performance, seo, structured  # noqa: F401  (import registers rules)
from .base import AuditContext, Rule, RuleSettings, register, registered_rules

ENTRY_POINT_GROUP = "site_auditor.rules"


def load_rules(
    select: set[str] | None = None,
    ignore: set[str] | None = None,
    include_plugins: bool = True,
) -> list[Rule]:
    """Instantiate rules. ``select``/``ignore`` accept ids or prefixes such as ``seo.``."""
    classes = registered_rules()
    if include_plugins:
        for ep in entry_points(group=ENTRY_POINT_GROUP):
            cls = ep.load()
            if isinstance(cls, type) and issubclass(cls, Rule):
                classes.setdefault(cls.id, cls)

    def matches(rule_id: str, patterns: set[str]) -> bool:
        return any(rule_id == p or rule_id.startswith(p) for p in patterns)

    chosen = []
    for rule_id, cls in sorted(classes.items()):
        if select and not matches(rule_id, select):
            continue
        if ignore and matches(rule_id, ignore):
            continue
        chosen.append(cls())
    return chosen


__all__ = ["AuditContext", "Rule", "RuleSettings", "load_rules", "register", "registered_rules"]
