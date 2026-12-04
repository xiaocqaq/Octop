"""Expert records from the octop.cloud market portal."""

from __future__ import annotations

from typing import Any

from octop.infra.market.normalize import order_slugs, pick_localized, valid_id
from octop.infra.market.source import cached

# Fine-grained packs are installed with their comprehensive role, not listed twice.
# Keep their detail/install URLs available for existing links and installations.
MERGED_EXPERT_SOURCES: dict[str, tuple[str, ...]] = {
    "role-dev": (
        "engineering",
        "ai-coding-coach",
        "superpowers-methodology",
        "tech-code-refactoring",
    ),
    "role-data": (
        "academic-statistical-analysis",
        "business-data-analysis",
        "finance-business-analysis",
        "sales-data-analysis",
    ),
    "role-pm": ("design-prd-writing", "marketing-competitor-analysis"),
    "role-design": ("design", "design-ui-prototype"),
    "role-qa": ("tech-test-automation",),
    "role-ops": (
        "marketing-ad-copywriting",
        "marketing-event-planning",
        "marketing-social-media-operation",
        "marketing-user-growth",
    ),
    "role-office": ("office-automation", "productivity", "business-operations"),
    "general-assistant": ("office-automation",),
}
GENERAL_ASSISTANT_DESCRIPTION = {
    "zh": "友好的通用助手，支持日常对话、信息检索和 Word、Excel、PPT、PDF 办公处理。",
    "en": "A friendly general assistant for everyday questions, research, and Word, Excel, PowerPoint and PDF work.",
}
_MERGED_SLUGS = frozenset(slug for sources in MERGED_EXPERT_SOURCES.values() for slug in sources)

# Curated programming/office catalog, plus the explicitly retained market observer.
_ENABLED_EXPERT_SLUGS = frozenset(
    {
        "academic-statistical-analysis",
        "ai-coding-coach",
        "business-data-analysis",
        "business-operations",
        "cowork-plugin-management",
        "design",
        "design-prd-writing",
        "design-ui-prototype",
        "engineering",
        "finance-business-analysis",
        "general-assistant",
        "hr-resume-screening",
        "karpathy-knowledge-base",
        "marketing-ad-copywriting",
        "marketing-competitor-analysis",
        "marketing-event-planning",
        "marketing-social-media-operation",
        "marketing-user-growth",
        "multi-agent-orchestrator",
        "office-automation",
        "ops-engineer",
        "productivity",
        "sales-data-analysis",
        "stock-assistant",
        "superpowers-methodology",
        "tech-code-refactoring",
        "tech-test-automation",
        "wechat-ops",
    }
)

_SCENE_ORDER = (
    "ecommerce",
    "finance",
    "content-creation",
    "lifestyle",
    "marketing",
    "mysticism",
    "academic",
    "legal",
    "tech",
    "education",
    "healthcare",
    "hr",
    "media",
    "design",
)


def list_market_experts(
    query: str = "",
    scene: str = "",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Return expert cards and the scene tabs present in the full catalog."""
    items = [
        _with_local_capabilities(item)
        for item in cached("experts")
        if isinstance(item.get("slug"), str)
        and item["slug"] in _ENABLED_EXPERT_SLUGS
        and item["slug"] not in _MERGED_SLUGS
    ]
    scenes = order_slugs((str(item.get("scene") or "") for item in items), _SCENE_ORDER)
    scene_key = scene.strip().lower()
    needle = query.strip().lower()
    filtered = [
        item
        for item in items
        if (not scene_key or str(item.get("scene") or "") == scene_key)
        and (not needle or needle in _haystack(item))
    ]
    return filtered, scenes


def get_market_expert(slug: str) -> dict[str, Any] | None:
    if not valid_id(slug) or slug not in _ENABLED_EXPERT_SLUGS:
        return None
    for item in cached("experts"):
        if item.get("slug") == slug:
            return _with_local_capabilities(item)
    return None


def _with_local_capabilities(item: dict[str, Any]) -> dict[str, Any]:
    if item.get("slug") == "general-assistant":
        return {**item, "description": dict(GENERAL_ASSISTANT_DESCRIPTION)}
    return item


def _haystack(item: dict[str, Any]) -> str:
    parts = [
        str(item.get("slug") or ""),
        pick_localized(item.get("label"), "zh"),
        pick_localized(item.get("label"), "en"),
        pick_localized(item.get("description"), "zh"),
        pick_localized(item.get("description"), "en"),
        str(item.get("scene") or ""),
        str(item.get("sub_scene") or ""),
    ]
    return " ".join(parts).lower()
