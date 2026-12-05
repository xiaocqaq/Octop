"""Team history tools use live authorization and real SQLite projections."""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from langchain_core.tools import StructuredTool
from pydantic import ValidationError

from octop.i18n import tr
from octop.infra.agents.teams.tools import build_team_history_tools
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.thread_messages import ThreadMessageInput
from octop.infra.db.services import RepoBundle


class _Roster:
    def __init__(self) -> None:
        self.ids = ["member", "shared"]

    def member_ids(self, host_agent_id: str) -> list[str]:
        assert host_agent_id == "host"
        return list(self.ids)


class _StoppedRegistry:
    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"ready history must not access registry.{name}")


@dataclass
class _HistoryEnv:
    repos: RepoBundle
    roster: _Roster
    tools: dict[str, StructuredTool]
    config: dict[str, Any]

    def seed(
        self,
        thread_id: str,
        *,
        agent_id: str = "member",
        user_id: int = 1,
        text: str = "evidence",
        role: str = "human",
        side_chat: bool = False,
        contributed: bool = False,
        expires_at: int | None = None,
        ensure_ascii: bool = False,
        last_active: int = 1,
    ) -> str:
        self.repos.thread_repo.insert(
            thread_id=thread_id,
            agent_id=agent_id,
            user_id=user_id,
            channel_type="web",
            session_key=f"direct:{thread_id}",
            title="Unrelated title",
            side_chat=side_chat,
            expires_at=expires_at,
            last_active=last_active,
        )
        self.repos.thread_repo.set_contributed(thread_id, contributed)
        payload = json.dumps({"type": role, "content": text}, ensure_ascii=ensure_ascii)
        self.repos.thread_message_repo.replace_all(
            thread_id, [ThreadMessageInput(None, role, payload, last_active)]
        )
        return payload

    async def call(self, tool_name: str, **args: Any) -> dict[str, Any]:
        return json.loads(await self.tools[tool_name].ainvoke(args))


@pytest.fixture
def history_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_HistoryEnv]:
    db = SqlitePool(tmp_path / "history.db")
    run_migrations(db)
    repos = RepoBundle.from_pool(db)
    for username in ("caller", "owner", "stranger"):
        repos.user_repo.create(username=username, password_hash="h", role="user")
    for agent_id, user_id, kind in (
        ("host", 1, "team"),
        ("member", 1, "expert"),
        ("shared", 2, "expert"),
        ("outsider", 1, "expert"),
        ("nested", 1, "team"),
    ):
        repos.agent_repo.create(agent_id=agent_id, user_id=user_id, name=agent_id, kind=kind)
    repos.agent_repo.set_shared("shared", True)
    roster = _Roster()
    config: dict[str, Any] = {"configurable": {"agent_id": "host", "user": "1"}}
    monkeypatch.setattr("octop.infra.agents.teams.tools.get_config", lambda: config)
    tools = build_team_history_tools(
        repos,
        roster,
        host_agent_id="host",
        registry=_StoppedRegistry(),  # type: ignore[arg-type]
    )
    try:
        yield _HistoryEnv(repos, roster, {tool.name: tool for tool in tools}, config)
    finally:
        db.close()


@pytest.mark.asyncio
async def test_direct_chat_is_listed_searched_and_read_without_starting_member(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    payload = env.seed("direct", text="direct chat evidence")
    env.repos.agent_repo.set_state("member", "stopped")
    listed = await env.call("team_list_threads")
    assert [row["thread_id"] for row in listed["threads"]] == ["direct"]
    assert listed["threads"][0]["history_status"] == "ready"
    found = await env.call("team_search_history", query="direct chat")
    assert [row["thread_id"] for row in found["matches"]] == ["direct"]
    page = await env.call("team_read_history", thread_id="direct")
    assert page["messages"][0]["message_json_fragment"] == payload
    assert page["history_status"] == "ready"


@pytest.mark.asyncio
async def test_shared_member_preserves_user_and_side_chat_isolation(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    for thread_id, user_id, side_chat, contributed, expires_at in (
        ("own", 1, False, False, None),
        ("own-side", 1, True, False, None),
        ("private-other", 2, False, False, None),
        ("contributed", 2, False, True, None),
        ("side-other", 2, True, True, None),
        ("temporary-own", 1, True, False, 9999999999),
    ):
        env.seed(
            thread_id,
            agent_id="shared",
            user_id=user_id,
            side_chat=side_chat,
            contributed=contributed,
            expires_at=expires_at,
        )
    visible = {"own", "own-side", "contributed"}
    listed = await env.call("team_list_threads")
    assert {row["thread_id"] for row in listed["threads"]} == visible
    found = await env.call("team_search_history", query="evidence")
    assert {row["thread_id"] for row in found["matches"]} == visible
    for thread_id in visible:
        page = await env.call("team_read_history", thread_id=thread_id)
        assert page["messages"]
    for thread_id in ("private-other", "side-other", "temporary-own"):
        result = await env.tools["team_read_history"].ainvoke({"thread_id": thread_id})
        assert result == tr("teams.history_forbidden", "zh")


@pytest.mark.asyncio
async def test_non_roster_and_removed_members_are_rejected_immediately(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    env.seed("outside", agent_id="outsider")
    env.seed("nested", agent_id="nested")
    env.roster.ids.append("nested")
    env.seed("removed")
    assert (await env.call("team_read_history", thread_id="removed"))["messages"]
    env.roster.ids.remove("member")
    for member_id, thread_id in (
        ("outsider", "outside"),
        ("nested", "nested"),
        ("member", "removed"),
    ):
        for tool_name, args in (
            ("team_list_threads", {"member_agent_id": member_id}),
            ("team_search_history", {"member_agent_id": member_id, "query": "evidence"}),
            ("team_read_history", {"thread_id": thread_id}),
        ):
            assert await env.tools[tool_name].ainvoke(args) == tr("teams.history_forbidden", "zh")
    assert (await env.call("team_list_threads"))["threads"] == []
    assert (await env.call("team_search_history", query="evidence"))["matches"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("resource", ["shared", "host"])
async def test_group_access_revocation_takes_effect_on_existing_tools(
    history_env: _HistoryEnv,
    resource: str,
) -> None:
    env = history_env
    env.seed("group-chat", agent_id="shared")
    if resource == "host":
        env.repos.agent_repo.set_shared("host", True)
        env.config["configurable"]["user"] = "3"
        env.repos.thread_repo.set_contributed("group-chat", True)
    group = env.repos.user_group_repo.create(name="Allowed", description=None)
    uid = int(env.config["configurable"]["user"])
    env.repos.user_group_member_repo.add(group.user_group_id, uid)
    env.repos.resource_group_grant_repo.replace("expert", resource, [group.user_group_id])
    assert (await env.call("team_read_history", thread_id="group-chat"))["messages"]
    env.repos.user_group_member_repo.remove(group.user_group_id, uid)
    for name, args in (
        ("team_list_threads", {"member_agent_id": "shared"}),
        ("team_search_history", {"member_agent_id": "shared", "query": "evidence"}),
        ("team_read_history", {"thread_id": "group-chat"}),
    ):
        assert await env.tools[name].ainvoke(args) == tr("teams.history_forbidden", "zh")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "configurable",
    [
        None,
        {},
        {"user": "1"},
        {"agent_id": "host"},
        {"agent_id": "member", "user": "1"},
        {"agent_id": "host", "user": "not-an-id"},
        {"agent_id": "host", "user": "999"},
        {"agent_id": "host", "user": "2"},
    ],
)
async def test_missing_or_forged_execution_identity_fails_closed(
    history_env: _HistoryEnv,
    configurable: dict[str, Any] | None,
) -> None:
    env = history_env
    env.seed("private")
    env.config.clear()
    if configurable is not None:
        env.config["configurable"] = configurable
    for name, args in (
        ("team_list_threads", {}),
        ("team_search_history", {"query": "evidence"}),
        ("team_read_history", {"thread_id": "private"}),
    ):
        assert await env.tools[name].ainvoke(args) == tr("teams.history_forbidden", "zh")


@pytest.mark.asyncio
async def test_disabled_user_cannot_reuse_bound_host_tools(history_env: _HistoryEnv) -> None:
    env = history_env
    env.seed("private")
    env.repos.user_repo.set_disabled(1, True)
    assert await env.tools["team_list_threads"].ainvoke({}) == tr("teams.history_forbidden", "zh")


@pytest.mark.asyncio
async def test_more_than_fifty_threads_and_search_matches_page_without_gaps(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    expected = {f"chat-{index:03d}" for index in range(63)}
    for index, thread_id in enumerate(sorted(expected)):
        env.seed(thread_id, text="body-only needle", last_active=index + 1)
    for tool_name, field, args in (
        ("team_list_threads", "threads", {}),
        ("team_search_history", "matches", {"query": "body-only needle"}),
    ):
        seen: list[str] = []
        offset = 0
        for _ in range(10):
            page = await env.call(tool_name, limit=17, offset=offset, **args)
            seen.extend(row["thread_id"] for row in page[field])
            if not page["has_more"]:
                assert page["next_offset"] is None
                break
            assert page["next_offset"] == offset + len(page[field])
            offset = page["next_offset"]
        else:
            pytest.fail("pagination did not terminate")
        assert len(seen) == len(set(seen)) == 63
        assert set(seen) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "query,ensure_ascii",
    [
        ("100%_literal", False),
        ('say "hello"', False),
        ("folder\\report", False),
        ("中文证据", True),
    ],
)
async def test_literal_body_query_handles_sql_and_json_escaping(
    history_env: _HistoryEnv,
    query: str,
    ensure_ascii: bool,
) -> None:
    env = history_env
    env.seed("match", text="x" * 1400 + query + " tail", ensure_ascii=ensure_ascii)
    env.seed("decoy", text="100xxliteral say hello folder/report unrelated")
    page = await env.call("team_search_history", query=query)
    assert [row["thread_id"] for row in page["matches"]] == ["match"]
    snippet = page["matches"][0]["snippet"]
    assert query in snippet or json.dumps(query, ensure_ascii=False)[1:-1] in snippet


@pytest.mark.asyncio
async def test_search_reports_unindexed_visible_history_and_never_system_messages(
    history_env: _HistoryEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = history_env
    env.seed("pending")
    env.seed("hidden-pending", agent_id="shared", user_id=2)
    env.seed("system", role="system")
    env.repos.thread_message_repo.mark_projection("pending", "pending")
    env.repos.thread_message_repo.mark_projection("hidden-pending", "pending")
    backfill = AsyncMock(return_value="pending")
    monkeypatch.setattr("octop.infra.history.checkpoint.ensure_thread_projection", backfill)
    page = await env.call("team_search_history", query="evidence")
    assert page["matches"] == []
    assert page["index_complete"] is False
    assert page["unindexed_threads"] == 1
    assert page["warning"] == tr("teams.history_incomplete", "zh")
    read = await env.call("team_read_history", thread_id="pending")
    assert read["history_status"] == "pending"
    assert read["error"] == tr("teams.history_unavailable", "zh")
    assert "messages" not in read
    env.repos.thread_message_repo.mark_projection("pending", "ready")
    ready = await env.call("team_search_history", query="evidence")
    assert ready["index_complete"] is True
    assert ready["unindexed_threads"] == 0
    assert ready["warning"] is None
    assert [row["thread_id"] for row in ready["matches"]] == ["pending"]


@pytest.mark.asyncio
async def test_permission_is_rechecked_after_on_demand_projection(
    history_env: _HistoryEnv,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env = history_env
    env.seed("slow")

    async def revoke(*args: Any) -> str:
        env.roster.ids.remove("member")
        return "ready"

    monkeypatch.setattr("octop.infra.history.checkpoint.ensure_thread_projection", revoke)
    result = await env.tools["team_read_history"].ainvoke({"thread_id": "slow"})
    assert result == tr("teams.history_forbidden", "zh")


@pytest.mark.asyncio
async def test_long_message_fragments_reassemble_exact_json_by_message_seq(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    payload = env.seed("long", text=('中文 "quoted" \\ line\n' * 1700))
    env.repos.thread_message_repo.append_if_ready(
        "long", [ThreadMessageInput(None, "ai", json.dumps({"content": "later"}), 2)]
    )
    newest = await env.call("team_read_history", thread_id="long", limit=1)
    assert [row["seq"] for row in newest["messages"]] == [2]
    assert newest["has_more"] is True
    older = await env.call(
        "team_read_history", thread_id="long", limit=1, offset=newest["next_offset"]
    )
    assert [row["seq"] for row in older["messages"]] == [1]
    assert older["has_more"] is False

    fragments = []
    offset = 0
    for _ in range(30):
        page = await env.call(
            "team_read_history", thread_id="long", message_seq=1, char_offset=offset
        )
        assert len(page["messages"]) == 1
        message = page["messages"][0]
        assert message["seq"] == 1
        assert message["char_offset"] == offset
        assert message["total_chars"] == len(payload)
        fragment = message["message_json_fragment"]
        assert 0 < len(fragment) <= 6000
        fragments.append(fragment)
        if message["next_char_offset"] is None:
            break
        assert message["next_char_offset"] == offset + len(fragment)
        offset = message["next_char_offset"]
    else:
        pytest.fail("long message continuation did not terminate")
    assert "".join(fragments) == payload
    assert json.loads("".join(fragments)) == json.loads(payload)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "name,args",
    [
        ("team_list_threads", {"limit": 0}),
        ("team_list_threads", {"limit": 101}),
        ("team_list_threads", {"offset": -1}),
        ("team_search_history", {"query": ""}),
        ("team_search_history", {"query": "x" * 301}),
        ("team_search_history", {"query": "x", "limit": 51}),
        ("team_search_history", {"query": "x", "offset": -1}),
        ("team_read_history", {"thread_id": "x", "limit": 31}),
        ("team_read_history", {"thread_id": "x", "offset": -1}),
        ("team_read_history", {"thread_id": "x", "message_seq": 0}),
        ("team_read_history", {"thread_id": "x", "char_offset": -1}),
    ],
)
async def test_tool_schema_rejects_invalid_paging_before_execution(
    history_env: _HistoryEnv,
    name: str,
    args: dict[str, Any],
) -> None:
    with pytest.raises(ValidationError):
        await history_env.tools[name].ainvoke(args)


@pytest.mark.asyncio
async def test_admin_still_respects_private_conversation_scope(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    env.repos.user_repo.set_role(3, "admin")
    env.config["configurable"]["user"] = "3"
    env.seed("peer-private", agent_id="shared", user_id=2)
    env.seed("admin-own", user_id=3)
    listed = await env.call("team_list_threads")
    assert [row["thread_id"] for row in listed["threads"]] == ["admin-own"]
    assert await env.tools["team_read_history"].ainvoke({"thread_id": "peer-private"}) == tr(
        "teams.history_forbidden", "zh"
    )


@pytest.mark.asyncio
async def test_read_pages_filter_system_rows_and_preserve_tool_evidence(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    env.seed("mixed", role="system", text="hidden instruction")
    env.repos.thread_message_repo.append_if_ready(
        "mixed", [ThreadMessageInput(None, "tool", json.dumps({"content": "evidence"}), 2)]
    )
    page = await env.call("team_read_history", thread_id="mixed")
    assert [row["seq"] for row in page["messages"]] == [2]
    assert page["messages"][0]["role"] == "tool"
    assert "evidence" in page["messages"][0]["message_json_fragment"]
    assert page["has_more"] is False


@pytest.fixture
def control_env(
    history_env: _HistoryEnv, monkeypatch: pytest.MonkeyPatch
) -> tuple[_HistoryEnv, Any]:
    from octop.infra.agents.teams.control_tools import build_team_control_tools

    monkeypatch.setattr(
        "octop.infra.agents.teams.control_tools.get_config", lambda: history_env.config
    )

    runtime = SimpleNamespace(
        _harness_manager=SimpleNamespace(
            team=SimpleNamespace(
                enabled=True,
                submit_peer=MagicMock(
                    return_value=SimpleNamespace(job_id="job-1", status="queued")
                ),
                inbox=SimpleNamespace(list=MagicMock(return_value=[]), cancel=MagicMock()),
            )
        ),
        _team_processor=SimpleNamespace(teams=SimpleNamespace(_gateway=None)),
        start=AsyncMock(),
        stop=AsyncMock(),
        reload=AsyncMock(),
        update=AsyncMock(),
        cancel_stream=MagicMock(),
        is_agent_active=MagicMock(return_value=False),
        get_row=history_env.repos.agent_repo.get,
    )
    tools = build_team_control_tools(
        history_env.repos, history_env.roster, host_agent_id="host", registry=runtime
    )
    history_env.tools.update({tool.name: tool for tool in tools})
    history_env.config["configurable"].update(thread_id="room", session_key="host:dashboard:1:dm")
    history_env.seed("room", agent_id="host")
    return history_env, runtime


@pytest.mark.asyncio
async def test_control_sends_to_existing_conversation_through_team_inbox(
    control_env: tuple[_HistoryEnv, Any],
) -> None:
    env, runtime = control_env
    env.seed("original-dm")
    result = await env.call(
        "team_send_message", thread_id="original-dm", message="Continue the fix"
    )
    assert result["thread_id"] == "original-dm"
    assert result["job_id"] == "job-1"
    args = runtime._harness_manager.team.submit_peer.call_args.kwargs
    assert args["to_agent_id"] == "member"
    assert args["source_thread_id"] == "room"
    assert args["metadata"]["target_thread_id"] == "original-dm"
    assert args["user_id"] == 1
    assert (
        len(
            env.repos.thread_repo.list_visible_for_agents(
                agent_ids=["member"], user_id=1, limit=100, offset=0
            )[0]
        )
        == 1
    )


@pytest.mark.asyncio
async def test_member_lifecycle_uses_owner_permissions(
    control_env: tuple[_HistoryEnv, Any],
) -> None:
    env, runtime = control_env
    status = await env.call("team_member_control", member_agent_id="member")
    assert status["agent_id"] == "member"
    await env.call("team_member_control", member_agent_id="member", action="start")
    runtime.start.assert_awaited_once_with("member")
    await env.call("team_member_control", member_agent_id="member", action="stop")
    runtime.stop.assert_awaited_once_with("member")
    for action in ("start", "stop", "restart"):
        denied = await env.tools["team_member_control"].ainvoke(
            {"member_agent_id": "shared", "action": action}
        )
        assert denied == tr("teams.control_owner_required", "zh")


@pytest.mark.asyncio
async def test_cancel_targets_original_thread_and_queued_jobs(
    control_env: tuple[_HistoryEnv, Any],
) -> None:
    env, runtime = control_env
    env.seed("original")
    inbox = runtime._harness_manager.team.inbox
    inbox.list.return_value = [
        SimpleNamespace(
            id="queued-job",
            target_agent_id="member",
            source_agent_id="host",
            user_id=1,
            source_thread_id="room",
            status="queued",
            metadata={"target_thread_id": "original"},
        )
    ]
    result = await env.call("team_thread_control", thread_id="original", action="cancel")
    assert result["cancelled_jobs"] == ["queued-job"]
    runtime.cancel_stream.assert_called_once_with("member", "original")
    inbox.cancel.assert_called_once_with("queued-job")


@pytest.mark.asyncio
async def test_update_member_uses_existing_validated_manager_update(
    control_env: tuple[_HistoryEnv, Any],
) -> None:
    env, runtime = control_env
    await env.call(
        "team_update_member",
        member_agent_id="member",
        name="New name",
        default_model="provider/model",
    )
    runtime.update.assert_awaited_once_with(
        "member", name="New name", default_model="provider/model"
    )
    denied = await env.tools["team_update_member"].ainvoke(
        {"member_agent_id": "shared", "name": "Forbidden"}
    )
    assert denied == tr("teams.control_owner_required", "zh")


@pytest.mark.asyncio
async def test_default_history_returns_five_user_rounds(history_env: _HistoryEnv) -> None:
    env = history_env
    env.seed("rounds")
    env.repos.thread_message_repo.replace_all(
        "rounds",
        [
            ThreadMessageInput(None, role, json.dumps({"content": str(index)}), index)
            for index, role in enumerate(["human", "ai", "tool", "assistant"] * 7, 1)
        ],
    )
    page = await env.call("team_read_history", thread_id="rounds")
    assert [message["seq"] for message in page["messages"]] == list(range(9, 29))
    assert page["rounds"] == 5
    older = await env.call(
        "team_read_history", thread_id="rounds", before_seq=page["next_before_seq"]
    )
    assert [message["seq"] for message in older["messages"]] == list(range(1, 9))
    assert older["has_more"] is False


@pytest.mark.asyncio
async def test_history_total_budget_keeps_cursor_and_long_message_expansion(
    history_env: _HistoryEnv,
) -> None:
    env = history_env
    env.seed("large-round")
    env.repos.thread_message_repo.replace_all(
        "large-round",
        [
            ThreadMessageInput(
                None, "human" if index == 1 else "tool", json.dumps({"content": "x" * 8000}), index
            )
            for index in range(1, 11)
        ],
    )
    page = await env.call("team_read_history", thread_id="large-round")
    assert sum(len(row["message_json_fragment"]) for row in page["messages"]) <= 24000
    assert [row["seq"] for row in page["messages"]] == [7, 8, 9, 10]
    assert page["next_before_seq"] == 7
    assert all(row["next_char_offset"] == 6000 for row in page["messages"])
    older = await env.call("team_read_history", thread_id="large-round", before_seq=7)
    assert [row["seq"] for row in older["messages"]] == [3, 4, 5, 6]


@pytest.mark.asyncio
async def test_control_rechecks_roster_and_private_visibility(
    control_env: tuple[_HistoryEnv, Any],
) -> None:
    env, runtime = control_env
    env.seed("other-private", agent_id="shared", user_id=2)
    denied = await env.tools["team_send_message"].ainvoke(
        {"thread_id": "other-private", "message": "do work"}
    )
    assert denied == tr("teams.history_forbidden", "zh")
    env.roster.ids.remove("member")
    assert await env.tools["team_member_control"].ainvoke(
        {"member_agent_id": "member", "action": "start"}
    ) == tr("teams.history_forbidden", "zh")
    runtime.start.assert_not_awaited()
    runtime._harness_manager.team.submit_peer.assert_not_called()


@pytest.mark.asyncio
async def test_cancel_expires_original_dm_approval_without_approving_or_touching_other_threads(
    control_env: tuple[_HistoryEnv, Any],
) -> None:
    from octop.infra.gateway.hitl.store import HitlPendingStore

    env, runtime = control_env
    env.seed("original-approval")
    store = HitlPendingStore()
    records = [
        store.register(
            thread_id=tid,
            agent_id="member",
            user_id=1,
            session_key="member:dashboard:1:dm",
            channel_type="dashboard",
            action_requests=[{"name": "execute", "args": {}}],
            review_configs=None,
        )
        for tid in ("original-approval", "another-dm")
    ]
    runtime._team_processor.hitl_coordinator = SimpleNamespace(
        expire_pending_for_thread=store.expire_pending_for_thread, store=store
    )
    runtime._team_processor.teams.cancel_member_hitl = MagicMock()
    status = await env.call("team_thread_control", thread_id="original-approval")
    assert status["phase"] == "hitl_paused"
    assert status["approval_pending"] is True
    result = await env.call("team_thread_control", thread_id="original-approval", action="cancel")
    assert result["approval_pending"] is False
    assert result["cancel_requested"] is True
    assert records[0].status == "expired"
    assert records[1].status == "pending"
    runtime._team_processor.teams.cancel_member_hitl.assert_called_once_with("original-approval")
    runtime.cancel_stream.assert_called_once_with("member", "original-approval")
