"""Existing member conversations use explicit, authorized inbox routing."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock

import pytest
from langchain_core.tools import ToolException
from octop_harness.teams.inbox import InboxMessage
from octop_harness.teams.util import PeerCall, PeerSession, build_one_shot_request

from octop.infra.agents.teams.team_manager import TeamManager, wire_host_dispatch
from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.thread_messages import ThreadMessageInput
from octop.infra.db.services import RepoBundle
from octop.infra.gateway.threads import ThreadRegistry


def _harness() -> SimpleNamespace:
    return SimpleNamespace(
        _invoke_peer=AsyncMock(),
        _build_peer_request=AsyncMock(),
        _after_peer=AsyncMock(),
    )


def _invoke_args() -> dict[str, Any]:
    return {
        "from_agent_id": "host",
        "to_agent_id": "member",
        "message": "continue the existing discussion",
        "user_id": 1,
        "source": "inbox",
        "source_thread_id": "room",
        "source_session_key": "host:dashboard:1:dm",
        "job_id": "job",
    }


@pytest.mark.asyncio
async def test_existing_thread_dispatch_bypasses_default_peer_thread() -> None:
    harness = _harness()
    prepare = AsyncMock(
        return_value=PeerSession(
            thread_id="original-dm",
            session_key="member:dashboard:1:dm",
            configurable={"peer_invoke_mode": "sync"},
            message="team assignment",
        )
    )
    stream = AsyncMock(return_value={"messages": []})
    wire_host_dispatch(
        harness, is_team=lambda _agent: True, stream_peer=stream, prepare_existing=prepare
    )

    request, _result = await harness._invoke_peer(**_invoke_args())

    assert request.thread_id == "original-dm"
    assert request.agent_id == "member"
    assert request.user == "1"
    assert request.messages == "team assignment"
    assert request.configurable["session_key"] == "member:dashboard:1:dm"
    assert request.configurable["peer_invoke_mode"] == "sync"
    harness._build_peer_request.assert_not_awaited()
    stream.assert_awaited_once_with(request, room_thread_id="room", speaker_id="member")
    call = prepare.await_args.args[0]
    assert (call.from_agent_id, call.to_agent_id, call.job_id) == ("host", "member", "job")
    assert harness._after_peer.await_args.args[1] == "original-dm"


@pytest.mark.asyncio
async def test_existing_thread_permission_failure_never_falls_back_to_new_thread() -> None:
    harness = _harness()
    prepare = AsyncMock(side_effect=ToolException("permission revoked"))
    stream = AsyncMock()
    wire_host_dispatch(
        harness, is_team=lambda _agent: True, stream_peer=stream, prepare_existing=prepare
    )

    with pytest.raises(ToolException, match="permission revoked"):
        await harness._invoke_peer(**_invoke_args())

    harness._build_peer_request.assert_not_awaited()
    stream.assert_not_awaited()
    harness._after_peer.assert_not_awaited()


@pytest.mark.asyncio
async def test_ordinary_ask_agent_keeps_default_peer_thread() -> None:
    harness = _harness()
    expected = build_one_shot_request(
        user_id=1, agent_id="member", text="ordinary task", source="inbox", thread_id="room~member"
    )
    harness._build_peer_request.return_value = expected
    prepare = AsyncMock(return_value=None)
    stream = AsyncMock(return_value={})
    wire_host_dispatch(
        harness, is_team=lambda _agent: True, stream_peer=stream, prepare_existing=prepare
    )

    request, _result = await harness._invoke_peer(**_invoke_args())

    assert request is expected
    harness._build_peer_request.assert_awaited_once()
    stream.assert_awaited_once_with(expected, room_thread_id="room", speaker_id="member")


@pytest.fixture
def existing_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SimpleNamespace]:
    db = SqlitePool(tmp_path / "existing-thread.db")
    run_migrations(db)
    repos = RepoBundle.from_pool(db)
    repos.user_repo.create(username="owner", password_hash="h", role="user")
    repos.user_repo.create(username="other", password_hash="h", role="user")
    repos.agent_repo.create(agent_id="host", user_id=1, name="Host", kind="team")
    repos.agent_repo.create(agent_id="member", user_id=1, name="Member", kind="expert")
    for thread_id, agent_id in (("room", "host"), ("original-dm", "member")):
        repos.thread_repo.insert(
            thread_id=thread_id,
            agent_id=agent_id,
            user_id=1,
            channel_type="dashboard",
            session_key=f"{agent_id}:dashboard:1:dm",
            title="Original title",
            last_active=1,
        )
        repos.thread_message_repo.replace_all(
            thread_id,
            [ThreadMessageInput("old", "human", json.dumps({"content": "old evidence"}), 1)],
        )
    roster = SimpleNamespace(ids=["member"])
    roster.member_ids = lambda _host: list(roster.ids)
    manager = SimpleNamespace(
        _repos=repos,
        teams=roster,
        get_row=repos.agent_repo.get,
        is_agent_active=lambda _agent: False,
    )
    threads = ThreadRegistry(session_repo=repos.session_repo, thread_repo=repos.thread_repo)
    hub = SimpleNamespace(is_turn_active=lambda _thread: False)
    hitl_store = SimpleNamespace(resolve_pending_for_thread=lambda *_args, **_kwargs: None)
    runtime = TeamManager(
        agent_manager=manager,
        thread_registry=threads,
        user_repo=repos.user_repo,
        thread_message_repo=repos.thread_message_repo,
        gateway=SimpleNamespace(ws_hub=hub),
        hitl_coordinator=SimpleNamespace(store=hitl_store),
    )
    message = InboxMessage(
        id="job",
        target_agent_id="member",
        source_agent_id="host",
        source_thread_id="room",
        message="continue the existing discussion",
        user_id=1,
        status="running",
        metadata={"target_thread_id": "original-dm", "session_key": "host:dashboard:1:dm"},
    )
    runtime._harness_team = SimpleNamespace(
        inbox=SimpleNamespace(get=lambda job: message if job == "job" else None)
    )
    runtime._dispatch_message = AsyncMock(return_value="team identity")
    projection = AsyncMock(return_value="ready")
    monkeypatch.setattr("octop.infra.history.checkpoint.ensure_thread_projection", projection)
    call_args = _invoke_args()
    call_args.pop("source")
    call = PeerCall(**call_args)
    try:
        yield SimpleNamespace(
            runtime=runtime,
            repos=repos,
            roster=roster,
            threads=threads,
            message=message,
            call=call,
            projection=projection,
            hub=hub,
            hitl_store=hitl_store,
        )
    finally:
        db.close()


@pytest.mark.asyncio
async def test_prepare_existing_thread_preserves_binding_title_and_prior_history(
    existing_env: Any,
) -> None:
    env = existing_env
    before = env.repos.thread_repo.get("original-dm")

    prepared = await env.runtime.prepare_existing_session(env.call)

    assert prepared.thread_id == "original-dm"
    assert prepared.session_key == "member:dashboard:1:dm"
    assert prepared.message == "continue the existing discussion"
    assert env.runtime.take_peer_prompt("member", "original-dm") == (
        "continue the existing discussion",
        "team identity",
    )
    assert env.repos.thread_repo.get("original-dm") == before
    rows, _ = env.repos.thread_message_repo.page("original-dm", limit=10)
    assert rows[0].message_id == "old"
    assert len(rows) == 2
    assert "continue the existing discussion" in rows[1].message_json
    env.projection.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_agent_id", "other"),
        ("target_agent_id", "other"),
        ("user_id", 2),
        ("source_thread_id", "other"),
        ("status", "cancelled"),
        ("status", "queued"),
    ],
)
async def test_prepare_existing_thread_rejects_forged_inbox_identity(
    existing_env: Any,
    field: str,
    value: Any,
) -> None:
    env = existing_env
    setattr(env.message, field, value)

    with pytest.raises(ToolException):
        await env.runtime.prepare_existing_session(env.call)

    assert env.repos.thread_message_repo.head("original-dm") == 1


@pytest.mark.asyncio
async def test_prepare_existing_thread_rejects_room_not_owned_by_caller(existing_env: Any) -> None:
    env = existing_env
    env.repos.thread_repo.insert(
        thread_id="private-room",
        agent_id="host",
        user_id=2,
        channel_type="dashboard",
        session_key="host:dashboard:2:dm",
        last_active=1,
    )
    env.message.source_thread_id = "private-room"
    args = _invoke_args()
    args.pop("source")
    args["source_thread_id"] = "private-room"

    with pytest.raises(ToolException):
        await env.runtime.prepare_existing_session(PeerCall(**args))

    assert env.repos.thread_message_repo.head("original-dm") == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("blocker", ["snapshot", "active", "approval"])
async def test_prepare_existing_thread_rejects_busy_target(existing_env: Any, blocker: str) -> None:
    env = existing_env
    if blocker == "snapshot":
        env.threads.snapshotting_threads.add("original-dm")
    elif blocker == "active":
        env.hub.is_turn_active = lambda _thread: True
    else:
        env.hitl_store.resolve_pending_for_thread = lambda *_args, **_kwargs: object()

    with pytest.raises(ToolException):
        await env.runtime.prepare_existing_session(env.call)

    assert env.repos.thread_message_repo.head("original-dm") == 1


@pytest.mark.asyncio
async def test_prepare_existing_thread_does_not_mark_pending_history_ready(
    existing_env: Any,
) -> None:
    env = existing_env
    env.repos.thread_message_repo.mark_projection("original-dm", "pending")
    env.projection.return_value = "pending"

    with pytest.raises(ToolException):
        await env.runtime.prepare_existing_session(env.call)

    assert env.repos.thread_message_repo.projection_status("original-dm") == "pending"
    assert env.repos.thread_message_repo.head("original-dm") == 1


@pytest.mark.asyncio
async def test_prepare_existing_thread_rechecks_roster_after_backfill(existing_env: Any) -> None:
    env = existing_env

    async def revoke(*_args: Any) -> str:
        env.roster.ids.clear()
        return "ready"

    env.projection.side_effect = revoke
    with pytest.raises(ToolException):
        await env.runtime.prepare_existing_session(env.call)

    assert env.repos.thread_message_repo.head("original-dm") == 1


def _streaming_harness(env: Any, *, explicit: bool, hitl: bool = False) -> Any:
    runtime = env.runtime
    harness = _harness()
    harness.inbox = runtime._harness_team.inbox
    if not explicit:
        env.message.metadata.pop("target_thread_id")
        harness._build_peer_request.return_value = build_one_shot_request(
            user_id=1,
            agent_id="member",
            text=env.message.message,
            source="inbox",
            thread_id="room~member",
            session_key="member:dashboard:1:dm",
        )

    async def initial() -> Any:
        if hitl:
            yield {"type": "hitl_required", "request": {}}

    async def resumed() -> Any:
        yield {"type": "done"}

    runtime._agent_manager.stream = Mock(side_effect=lambda *_args: initial())
    runtime._agent_manager.resume_hitl = Mock(side_effect=lambda *_args, **_kwargs: resumed())
    runtime._prepare_member_request = AsyncMock()
    runtime._relay_chunk = AsyncMock()
    runtime._clear_live_member = AsyncMock()
    runtime._peer_result_messages = AsyncMock(return_value=[])
    runtime._announce_member_hitl = AsyncMock()
    runtime.install_host_dispatch(harness)
    return harness


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("window", ["enrich", "host_idle", "member_load"])
@pytest.mark.parametrize("invalidation", ["cancelled", "retargeted", "missing"])
async def test_inbox_job_invalidated_before_stream_never_starts_model(
    existing_env: Any,
    explicit: bool,
    window: str,
    invalidation: str,
) -> None:
    env = existing_env
    harness = _streaming_harness(env, explicit=explicit)

    async def invalidate(*_args: Any) -> bool:
        if invalidation == "cancelled":
            env.message.status = "cancelled"
        elif invalidation == "retargeted":
            env.message.target_agent_id = "another-member"
        else:
            harness.inbox.get = lambda _job: None
        env.hub.is_turn_active = lambda _thread: False
        return True

    if window == "enrich":
        original = harness._enrich_request

        async def enrich(*args: Any) -> Any:
            request = await original(*args)
            await invalidate()
            return request

        harness._enrich_request = enrich
    elif window == "host_idle":
        env.hub.is_turn_active = lambda thread: thread == "room"
        env.runtime._wait_host_dispatch_idle = AsyncMock(side_effect=invalidate)
    else:
        env.runtime._prepare_member_request = AsyncMock(side_effect=invalidate)

    with pytest.raises(ToolException):
        await harness._invoke_peer(**_invoke_args())

    env.runtime._agent_manager.stream.assert_not_called()
    env.runtime._agent_manager.resume_hitl.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("invalidation", ["cancelled", "retargeted", "missing"])
async def test_inbox_job_invalidated_during_hitl_never_resumes_model(
    existing_env: Any,
    explicit: bool,
    invalidation: str,
) -> None:
    env = existing_env
    harness = _streaming_harness(env, explicit=explicit, hitl=True)
    env.runtime._open_member_hitl = AsyncMock(
        return_value=({"type": "hitl_required", "pending_id": "approval"}, "approval")
    )

    async def decide(_pending_id: str) -> list[dict[str, str]]:
        if invalidation == "cancelled":
            env.message.status = "cancelled"
        elif invalidation == "retargeted":
            env.message.target_agent_id = "another-member"
        else:
            harness.inbox.get = lambda _job: None
        return [{"type": "approve"}]

    env.runtime._wait_member_hitl = AsyncMock(side_effect=decide)
    env.runtime._expire_hitl = Mock()
    with pytest.raises(ToolException):
        await harness._invoke_peer(**_invoke_args())

    env.runtime._agent_manager.stream.assert_called_once()
    env.runtime._agent_manager.resume_hitl.assert_not_called()
    env.runtime._expire_hitl.assert_called_once_with("approval")


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
async def test_live_inbox_job_still_starts_member_stream(existing_env: Any, explicit: bool) -> None:
    env = existing_env
    harness = _streaming_harness(env, explicit=explicit)

    request, _result = await harness._invoke_peer(**_invoke_args())

    assert request.thread_id == ("original-dm" if explicit else "room~member")
    env.runtime._agent_manager.stream.assert_called_once()
    harness._after_peer.assert_awaited_once()


@pytest.mark.asyncio
async def test_existing_thread_runs_through_real_agent_manager(
    existing_env: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from octop.infra.agents.manager import AgentManager
    from octop.infra.utils.paths import PathLayout

    env = existing_env
    harness = _streaming_harness(env, explicit=True)
    manager = AgentManager(repos=env.repos, paths=PathLayout(tmp_path / "runtime"))
    manager._teams = env.roster
    env.runtime._agent_manager = manager
    # Match the server composition root: inject TeamManager itself, not a wrapper.
    manager.set_team_processor(env.runtime)
    opened: list[tuple[str, str]] = []

    async def stream(agent_id: str, payload: dict[str, Any]) -> Any:
        opened.append((agent_id, payload["thread_id"]))
        yield {"type": "token", "content": "expert reply"}
        yield {"type": "done"}

    manager._harness_manager = SimpleNamespace(stream=stream)
    monkeypatch.setattr("octop.infra.agents.manager.attach_managed_turn", AsyncMock())

    original = env.repos.thread_repo.get("original-dm")
    request, result = await harness._invoke_peer(**_invoke_args())

    assert request.thread_id == "original-dm"
    assert opened == [("member", "original-dm")]
    assert env.repos.thread_repo.get("original-dm") == original
    assert env.repos.thread_repo.get("room~member") is None
    assert result["stream_text"] == "expert reply"
    assert not manager.is_agent_active("member")
    harness._after_peer.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
async def test_live_inbox_job_resumes_approval_with_bound_request(
    existing_env: Any, explicit: bool
) -> None:
    env = existing_env
    harness = _streaming_harness(env, explicit=explicit, hitl=True)
    env.runtime._open_member_hitl = AsyncMock(
        return_value=({"type": "hitl_required", "pending_id": "approval"}, "approval")
    )
    env.runtime._wait_member_hitl = AsyncMock(return_value=[{"type": "approve"}])
    env.runtime._expire_hitl = Mock()

    request, _result = await harness._invoke_peer(**_invoke_args())

    resumed = env.runtime._agent_manager.resume_hitl.call_args
    assert resumed.args == ("member", request.thread_id, [{"type": "approve"}])
    assert resumed.kwargs["team_request"]["thread_id"] == request.thread_id
    assert resumed.kwargs["team_request"]["configurable"]["_octop_inbox_job"]["job_id"]
    harness._after_peer.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_user", [True, False, None, {}, [], 0, "bogus"])
async def test_team_inbox_rejects_malformed_caller_identity(
    existing_env: Any, invalid_user: Any
) -> None:
    env = existing_env
    harness = _streaming_harness(env, explicit=True)

    async def forge(_speaker_id: str, payload: dict[str, Any]) -> None:
        payload["user"] = invalid_user

    env.runtime._prepare_member_request = AsyncMock(side_effect=forge)
    with pytest.raises(ToolException):
        await harness._invoke_peer(**_invoke_args())
    env.runtime._agent_manager.stream.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("explicit", [False, True])
@pytest.mark.parametrize("revocation", ["member", "user"])
async def test_team_inbox_rechecks_access_after_member_load(
    existing_env: Any,
    explicit: bool,
    revocation: str,
) -> None:
    env = existing_env
    harness = _streaming_harness(env, explicit=explicit)

    async def revoke(*_args: Any) -> None:
        if revocation == "member":
            env.roster.ids.clear()
        else:
            env.repos.user_repo.set_disabled(1, True)

    env.runtime._prepare_member_request = AsyncMock(side_effect=revoke)
    with pytest.raises(ToolException):
        await harness._invoke_peer(**_invoke_args())

    env.runtime._agent_manager.stream.assert_not_called()


@pytest.mark.asyncio
async def test_non_team_inbox_keeps_peer_dispatch_compatible(existing_env: Any) -> None:
    env = existing_env
    env.repos.agent_repo.create(agent_id="peer", user_id=1, name="Peer", kind="expert")
    env.roster.ids.clear()
    env.message.source_agent_id = "peer"
    env.message.source_thread_id = "peer-room"
    env.message.metadata["session_key"] = "peer:dashboard:1:dm"
    harness = _streaming_harness(env, explicit=False)
    args = _invoke_args()
    args.update(
        from_agent_id="peer",
        source_thread_id="peer-room",
        source_session_key="peer:dashboard:1:dm",
    )

    await harness._invoke_peer(**args)

    env.runtime._agent_manager.stream.assert_called_once()


@pytest.mark.asyncio
async def test_unmarked_host_inbox_followup_still_streams(existing_env: Any) -> None:
    env = existing_env
    _streaming_harness(env, explicit=False)
    env.message.status = "cancelled"
    request = build_one_shot_request(
        user_id=1,
        agent_id="host",
        text="summarize results",
        source="inbox",
        thread_id="room",
    )

    await env.runtime.stream_peer_to_room(request, room_thread_id="room", speaker_id="host")

    env.runtime._agent_manager.stream.assert_called_once()
