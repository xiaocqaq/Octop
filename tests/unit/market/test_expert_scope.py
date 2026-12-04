"""The approved expert market scope applies to listing and fresh installs."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import Mock

import pytest

from octop.infra.market import experts
from octop.infra.market.install import install_portal_expert


def test_market_hides_removed_experts_and_keeps_the_stock_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {"slug": "engineering", "label": {"zh": "工程专家"}, "scene": "tech"},
        {"slug": "office-automation", "label": {"zh": "办公自动化"}, "scene": "hr"},
        {"slug": "stock-assistant", "label": {"zh": "老钱 · 证券观察员"}, "scene": "finance"},
        {"slug": "tencentcloud-api", "scene": "tech"},
        {"slug": "cvm-ai-doctor", "scene": "tech"},
        {"slug": "legal-contract-drafting", "scene": "legal"},
        {"slug": "mysticism-bazi-analysis", "scene": "mysticism"},
        {"slug": [], "scene": "tech"},
    ]
    monkeypatch.setattr(experts, "cached", lambda _scope: rows)
    listed, scenes = experts.list_market_experts()
    assert [row["slug"] for row in listed] == [
        "stock-assistant",
    ]
    assert scenes == ["finance"]
    # Hidden source packs remain usable through old detail and install links.
    assert experts.get_market_expert("engineering")["slug"] == "engineering"
    assert experts.get_market_expert("office-automation")["slug"] == "office-automation"
    assert experts.get_market_expert("stock-assistant")["slug"] == "stock-assistant"
    found, _ = experts.list_market_experts(query="证券")
    assert [row["slug"] for row in found] == ["stock-assistant"]
    found, _ = experts.list_market_experts(scene="legal")
    assert found == []


def test_comprehensive_roles_replace_twenty_duplicate_cards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slugs = experts._ENABLED_EXPERT_SLUGS
    rows = [{"slug": slug, "scene": "tech"} for slug in sorted(slugs)]
    monkeypatch.setattr(experts, "cached", lambda _scope: rows)
    listed, _ = experts.list_market_experts()
    assert {row["slug"] for row in listed} == {
        "cowork-plugin-management",
        "general-assistant",
        "hr-resume-screening",
        "karpathy-knowledge-base",
        "multi-agent-orchestrator",
        "ops-engineer",
        "stock-assistant",
        "wechat-ops",
    }
    roles = {
        key: group
        for key, group in experts.MERGED_EXPERT_SOURCES.items()
        if key.startswith("role-")
    }
    assert len(roles) == 7
    assert experts.MERGED_EXPERT_SOURCES["general-assistant"] == ("office-automation",)
    sources = [slug for group in roles.values() for slug in group]
    assert len(sources) == len(set(sources)) == 20
    for slug in sources:
        assert experts.get_market_expert(slug) is not None
        assert experts.list_market_experts(query=slug)[0] == []


def test_general_assistant_advertises_office_and_remains_searchable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = {"slug": "general-assistant", "description": {"zh": "Original"}}
    monkeypatch.setattr(experts, "cached", lambda _scope: [row])
    listed, _ = experts.list_market_experts(query="Excel")
    assert len(listed) == 1
    assert "Word" in listed[0]["description"]["zh"]
    assert experts.get_market_expert("general-assistant") == listed[0]
    assert row["description"]["zh"] == "Original"


@pytest.mark.parametrize(
    "slug",
    [
        "tencentcloud-api",
        "cvm-ai-doctor",
        "cvm-cluster-doctor",
        "ai-safety-guardian",
        "ecommerce-pricing-analysis",
        "ecommerce-product-copywriting",
        "ecommerce-product-selection",
        "ecommerce-promotion-planning",
        "ecommerce-user-profiling",
        "education-training-program",
        "finance-financial-report-analysis",
        "legal-contract-drafting",
        "legal-contract-generation",
        "media-short-video-copy",
        "media-video-editing",
        "news-trend",
    ],
)
def test_removed_experts_cannot_be_downloaded_through_the_market(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    slug: str,
) -> None:
    fetch = Mock(side_effect=AssertionError("removed experts must not access the portal"))
    monkeypatch.setattr(experts, "cached", fetch)
    assert experts.get_market_expert(slug) is None
    assert install_portal_expert(slug, tmp_path) is None
    fetch.assert_not_called()
    assert list(tmp_path.iterdir()) == []
