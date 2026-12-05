"""On-demand projection for team tools must not depend on HTTP history adapters."""

from __future__ import annotations

import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from langchain_core.messages import HumanMessage

from octop.infra.db.repos.thread_messages import ThreadMessageRepo
from octop.infra.history import checkpoint


def _runtime(status: str = "pending") -> tuple[SimpleNamespace, MagicMock]:
    repo = MagicMock(spec=ThreadMessageRepo)
    repo.projection_status.return_value = status
    registry = SimpleNamespace(
        get_agent=MagicMock(),
        try_begin_history_backfill=MagicMock(return_value=True),
        end_history_backfill=MagicMock(),
    )
    return registry, repo


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["ready", "queued", "running"])
async def test_existing_projection_does_not_start_duplicate_work(status: str) -> None:
    registry, repo = _runtime(status)

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == status

    registry.try_begin_history_backfill.assert_not_called()
    registry.get_agent.assert_not_called()
    registry.end_history_backfill.assert_not_called()
    repo.mark_projection.assert_not_called()
    repo.replace_all.assert_not_called()


@pytest.mark.asyncio
async def test_busy_agent_returns_pending_without_reading_history() -> None:
    registry, repo = _runtime()
    registry.try_begin_history_backfill.return_value = False

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == "pending"

    registry.try_begin_history_backfill.assert_called_once_with("agt")
    registry.get_agent.assert_not_called()
    registry.end_history_backfill.assert_not_called()
    repo.mark_projection.assert_not_called()
    repo.replace_all.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["pending", "failed"])
@pytest.mark.parametrize("raises", [False, True])
async def test_unavailable_agent_preserves_status_and_releases_reservation(
    status: str, raises: bool
) -> None:
    registry, repo = _runtime(status)
    registry.get_agent.return_value = None
    if raises:
        registry.get_agent.side_effect = RuntimeError("agent is not running")

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == status

    registry.get_agent.assert_called_once_with("agt")
    registry.end_history_backfill.assert_called_once_with("agt")
    repo.mark_projection.assert_not_called()
    repo.replace_all.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("sqlite", [False, True])
async def test_projection_publishes_snapshot_or_async_history_off_loop(
    monkeypatch: pytest.MonkeyPatch, sqlite: bool
) -> None:
    registry, repo = _runtime()
    raw = [HumanMessage(content="saved", id="u1")]
    harness = SimpleNamespace(aget_history=AsyncMock(return_value=raw))
    registry.get_agent.return_value = harness
    event_loop_thread = threading.get_ident()
    worker_threads: list[int] = []

    def snapshot(_harness: object, _thread_id: str) -> list[HumanMessage] | None:
        worker_threads.append(threading.get_ident())
        return raw if sqlite else None

    def publish(_thread_id: str, _messages: object) -> None:
        worker_threads.append(threading.get_ident())

    snapshot_mock = MagicMock(side_effect=snapshot)
    monkeypatch.setattr(checkpoint, "_isolated_sqlite_checkpoint_messages", snapshot_mock)
    repo.replace_all.side_effect = publish

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == "ready"

    snapshot_mock.assert_called_once_with(harness, "thr")
    repo.mark_projection.assert_called_once_with("thr", "running")
    thread_id, projected = repo.replace_all.call_args.args
    assert thread_id == "thr"
    assert [item.message_id for item in projected] == ["u1"]
    assert json.loads(projected[0].message_json)["data"]["content"] == "saved"
    assert worker_threads and all(worker != event_loop_thread for worker in worker_threads)
    if sqlite:
        harness.aget_history.assert_not_awaited()
    else:
        harness.aget_history.assert_awaited_once_with("thr", limit=1_000_000)
    registry.end_history_backfill.assert_called_once_with("agt")


@pytest.mark.asyncio
@pytest.mark.parametrize("sqlite", [False, True])
async def test_successful_empty_history_can_publish_ready(
    monkeypatch: pytest.MonkeyPatch, sqlite: bool
) -> None:
    registry, repo = _runtime()
    registry.get_agent.return_value = SimpleNamespace(aget_history=AsyncMock(return_value=[]))
    monkeypatch.setattr(
        checkpoint, "_isolated_sqlite_checkpoint_messages", lambda *_: [] if sqlite else None
    )

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == "ready"

    repo.replace_all.assert_called_once_with("thr", [])
    registry.end_history_backfill.assert_called_once_with("agt")


@pytest.mark.asyncio
@pytest.mark.parametrize("sqlite", [False, True])
async def test_history_read_failure_never_publishes_empty_ready(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, sqlite: bool
) -> None:
    registry, repo = _runtime()
    error = RuntimeError("checkpoint read failed")
    harness = SimpleNamespace(aget_history=AsyncMock(side_effect=error))
    registry.get_agent.return_value = harness
    snapshot = MagicMock(side_effect=error) if sqlite else MagicMock(return_value=None)
    monkeypatch.setattr(checkpoint, "_isolated_sqlite_checkpoint_messages", snapshot)

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == "failed"

    assert repo.mark_projection.call_args_list == [
        call("thr", "running"),
        call("thr", "failed", error="checkpoint read failed"),
    ]
    repo.replace_all.assert_not_called()
    registry.end_history_backfill.assert_called_once_with("agt")
    assert "history projection backfill failed" in caplog.text
    if sqlite:
        harness.aget_history.assert_not_awaited()


@pytest.mark.asyncio
async def test_harness_without_history_reader_fails_instead_of_publishing_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, repo = _runtime()
    registry.get_agent.return_value = SimpleNamespace()
    monkeypatch.setattr(checkpoint, "_isolated_sqlite_checkpoint_messages", lambda *_: None)

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == "failed"

    assert repo.mark_projection.call_args.args == ("thr", "failed")
    assert "aget_history" in repo.mark_projection.call_args.kwargs["error"]
    repo.replace_all.assert_not_called()
    registry.end_history_backfill.assert_called_once_with("agt")


@pytest.mark.asyncio
async def test_publish_failure_marks_failed_and_releases_reservation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, repo = _runtime()
    monkeypatch.setattr(checkpoint, "_isolated_sqlite_checkpoint_messages", lambda *_: [])
    repo.replace_all.side_effect = RuntimeError("write failed")

    assert await checkpoint.ensure_thread_projection(registry, repo, "agt", "thr") == "failed"

    repo.mark_projection.assert_called_with("thr", "failed", error="write failed")
    registry.end_history_backfill.assert_called_once_with("agt")
