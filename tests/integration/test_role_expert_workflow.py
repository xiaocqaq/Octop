"""Role templates use the existing expert installation and team APIs."""

from __future__ import annotations

from typing import Any

import pytest


async def test_install_role_experts_and_add_them_to_an_existing_team_flow(
    env_with_provider: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "octop.infra.agents.experts.merged.merged_expert_files",
        lambda _expert_id: [("skills/example/SKILL.md", b"# Example skill")],
    )
    client, _server, auth = env_with_provider
    listing = await client.get("/api/experts", headers=auth)
    assert listing.status_code == 200
    role_ids = {row["id"] for row in listing.json() if row["id"].startswith("role-")}
    assert len(role_ids) == 7
    members: list[str] = []
    for template in ("role-dev", "role-pm"):
        detail = await client.get(f"/api/experts/{template}", headers=auth)
        assert detail.status_code == 200
        assert detail.json()["prompt_files"] == ["AGENTS.md"]
        created = await client.post(
            f"/api/agents/from-expert/{template}",
            headers=auth,
            json={"name": template},
        )
        assert created.status_code == 201, created.text
        assert template == created.json()["expert_id"]
        members.append(created.json()["agent_id"])
    team = await client.post(
        "/api/teams", headers=auth, json={"name": "Delivery team", "member_ids": members}
    )
    assert team.status_code == 200, team.text
    assert team.json()["kind"] == "team"
    assert set(members) == set(team.json()["member_ids"])


async def test_failed_role_source_install_rolls_back_agent(
    env_with_provider: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from octop.infra.market.errors import PortalMarketError

    def unavailable(_expert_id: str) -> list[tuple[str, bytes]]:
        raise PortalMarketError("source unavailable")

    monkeypatch.setattr("octop.infra.agents.experts.merged.merged_expert_files", unavailable)
    client, _server, auth = env_with_provider
    before = await client.get("/api/agents", headers=auth)
    response = await client.post(
        "/api/agents/from-expert/role-office",
        headers=auth,
        json={"name": "incomplete-office"},
    )
    assert response.status_code >= 400, response.text
    assert response.json()["error"]["code"] == "EXPERT_MARKET_FAILED"
    after = await client.get("/api/agents", headers=auth)
    assert after.json() == before.json()


@pytest.mark.parametrize("slug", ["tencentcloud-api", "media-video-editing"])
async def test_removed_expert_market_entries_cannot_be_installed(env: Any, slug: str) -> None:
    client, _server, auth = env
    detail = await client.get(f"/api/experts/hub/{slug}", headers=auth)
    assert detail.status_code == 404
    installed = await client.post(
        f"/api/experts/hub/{slug}/install", headers=auth, json={"name": "removed expert"}
    )
    assert installed.status_code == 404
    assert installed.json()["error"]["code"] == "NOT_FOUND"
