"""Read legacy checkpoints and publish thread projections without HTTP adapters."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from pathlib import Path
from typing import TYPE_CHECKING, Any

from langchain_core.runnables import RunnableConfig

from octop.infra.history.projection import message_inputs

if TYPE_CHECKING:
    from octop.infra.db.repos.thread_messages import ThreadMessageRepo

logger = logging.getLogger(__name__)


def _slice_message_page(
    raw: list[Any],
    *,
    limit: int,
    offset: int,
) -> tuple[list[Any], bool]:
    """Return a chronological page skipping *offset* messages from the end."""
    if not raw:
        return [], False
    offset = max(0, offset)
    end_idx = len(raw) - offset
    if end_idx <= 0:
        return [], False
    start_idx = max(0, end_idx - limit)
    page = raw[start_idx:end_idx]
    has_more = len(raw) > offset + limit
    return page, has_more


async def _load_checkpoint_messages(
    harness: Any,
    thread_id: str,
    limit: int,
    offset: int = 0,
) -> tuple[list[Any], bool]:
    """Load LangGraph messages for a thread from the agent checkpointer."""
    fetch_limit = offset + limit + 1
    if hasattr(harness, "aget_history"):
        try:
            msgs = list(await harness.aget_history(thread_id, limit=fetch_limit))
            if msgs:
                return _slice_message_page(msgs, limit=limit, offset=offset)
        except Exception:
            logger.warning(
                "aget_history failed for thread=%s",
                thread_id,
                exc_info=True,
            )
    if hasattr(harness, "graph"):
        try:
            state = await harness.graph.aget_state({"configurable": {"thread_id": thread_id}})
            raw = list((state.values or {}).get("messages") or [])
            return _slice_message_page(raw, limit=limit, offset=offset)
        except Exception:
            logger.warning(
                "graph.aget_state failed for thread=%s",
                thread_id,
                exc_info=True,
            )
    return [], False


def _isolated_sqlite_checkpoint_messages(
    harness: Any,
    thread_id: str,
) -> list[Any] | None:
    """Read the newest SQLite checkpoint through a separate read-only connection.

    ``None`` means the harness is not backed by a discoverable SQLite saver.
    Once SQLite is detected, failures are raised instead of falling back to the
    live saver connection: availability of new turns is more important than a
    legacy UI backfill.
    """
    checkpoint = getattr(harness, "_checkpointer_instance", None)
    if checkpoint is None:
        return None

    backend = getattr(checkpoint, "_backend", None)
    raw_path = getattr(backend, "_db_path", None)
    saver = getattr(checkpoint, "_checkpointer", checkpoint)
    disk_saver = getattr(saver, "_disk", saver)
    live_conn = getattr(disk_saver, "conn", None)
    if raw_path is None and isinstance(live_conn, sqlite3.Connection):
        rows = live_conn.execute("PRAGMA database_list").fetchall()
        raw_path = next((row[2] for row in rows if row[1] == "main"), None)
    if raw_path is None or str(raw_path) == ":memory:":
        return None

    from langgraph.checkpoint.sqlite import SqliteSaver  # noqa: PLC0415

    uri = f"{Path(raw_path).resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
    try:
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        serde = getattr(disk_saver, "serde", None)
        rebind = getattr(serde, "with_connection", None)
        if callable(rebind):
            serde = rebind(conn)
        isolated = SqliteSaver(conn=conn, serde=serde)
        # This is an existing database: skip setup DDL/executescript, which
        # would end the read transaction. Rows and referenced bodies must come
        # from this connection's same snapshot, never the live saver/cache.
        isolated.is_setup = True
        conn.execute("BEGIN")
        config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
        for checkpoint_tuple in isolated.list(config, limit=1):
            messages = checkpoint_tuple.checkpoint.get("channel_values", {}).get("messages", [])
            return list(messages) if isinstance(messages, list) else []
        return []
    finally:
        conn.close()


async def ensure_thread_projection(
    registry: Any,
    repo: ThreadMessageRepo,
    agent_id: str,
    thread_id: str,
) -> str:
    """Project an idle, running agent's legacy history without starting it."""
    status = await asyncio.to_thread(repo.projection_status, thread_id)
    if status in ("ready", "queued", "running"):
        return status
    if not registry.try_begin_history_backfill(agent_id):
        return "pending"
    try:
        try:
            harness = registry.get_agent(agent_id)
        except Exception:
            return status
        if harness is None:
            return status
        await asyncio.to_thread(repo.mark_projection, thread_id, "running")
        raw = await asyncio.to_thread(_isolated_sqlite_checkpoint_messages, harness, thread_id)
        if raw is None:
            # The API loader swallows read failures; a projection must never publish those as empty.
            raw = list(await harness.aget_history(thread_id, limit=1_000_000))
        projected = await asyncio.to_thread(message_inputs, raw)
        await asyncio.to_thread(repo.replace_all, thread_id, projected)
        return "ready"
    except Exception as exc:
        logger.exception(
            "history projection backfill failed for agent=%s thread=%s", agent_id, thread_id
        )
        await asyncio.to_thread(repo.mark_projection, thread_id, "failed", error=str(exc)[:500])
        return "failed"
    finally:
        registry.end_history_backfill(agent_id)
