"""Threads table — conversation metadata for history listing and /resume."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass, field

from octop.infra.db.pool import DatabasePool
from octop.infra.db.repos._base import (
    DbRow,
    bool_int,
    map_rows,
    now_ts,
    sql_in_placeholders,
)
from octop.infra.utils.thread_artifact import (
    MAX_THREAD_ARTIFACTS,
    ThreadArtifact,
    merge_thread_artifacts,
    parse_thread_artifacts,
    serialize_thread_artifacts,
)

__all__ = [
    "MAX_THREAD_ARTIFACTS",
    "ThreadArtifact",
    "ThreadRepo",
    "ThreadRow",
    "clip_thread_title",
    "merge_thread_artifacts",
    "parse_thread_artifacts",
    "serialize_thread_artifacts",
]


@dataclass(frozen=True)
class ThreadRow:
    id: int
    thread_id: str
    agent_id: str
    user_id: int
    channel_type: str
    session_key: str
    title: str | None
    last_active: int
    created_at: int
    pinned: bool = False
    model_ref: str | None = None
    reasoning_mode: str | None = None
    reasoning_effort: str | None = None
    artifacts: tuple[ThreadArtifact, ...] = field(default_factory=tuple)
    conversation_mode: str | None = None
    pending_plan_path: str | None = None
    hitl_policy: str | None = None
    contributed: bool = False
    side_chat: bool = False
    source_thread_id: str | None = None
    copied_messages: int = 0
    expires_at: int | None = None
    gc_claimed_at: int | None = None

    @classmethod
    def from_row(cls, r: DbRow) -> ThreadRow:
        try:
            raw_artifacts = r["artifacts"]
        except (KeyError, IndexError):
            raw_artifacts = None
        try:
            conversation_mode = r["conversation_mode"]
        except (KeyError, IndexError):
            conversation_mode = None
        try:
            pending_plan_path = r["pending_plan_path"]
        except (KeyError, IndexError):
            pending_plan_path = None
        try:
            hitl_policy = r["hitl_policy"]
        except (KeyError, IndexError):
            hitl_policy = None
        try:
            contributed = bool(r["contributed"])
        except (KeyError, IndexError):
            contributed = False
        return cls(
            id=r["id"],
            thread_id=r["thread_id"],
            agent_id=r["agent_id"],
            user_id=r["user_id"],
            channel_type=r["channel_type"],
            session_key=r["session_key"],
            title=r["title"],
            last_active=r["last_active"],
            created_at=r["created_at"],
            pinned=bool(r["pinned"]),
            model_ref=r["model_ref"],
            reasoning_mode=r["reasoning_mode"],
            reasoning_effort=r["reasoning_effort"],
            artifacts=tuple(parse_thread_artifacts(raw_artifacts)),
            conversation_mode=str(conversation_mode) if conversation_mode else None,
            pending_plan_path=str(pending_plan_path) if pending_plan_path else None,
            hitl_policy=str(hitl_policy) if hitl_policy else None,
            contributed=contributed,
            side_chat=bool(r["side_chat"]),
            source_thread_id=r["source_thread_id"],
            copied_messages=int(r["copied_messages"]),
            expires_at=r["expires_at"],
            gc_claimed_at=r["gc_claimed_at"],
        )


def clip_thread_title(title: str, *, max_len: int = 40) -> str:
    """Bound stored thread titles; longer names end with an ellipsis.

    Whitespace is collapsed so auto-titles from multi-line messages stay tidy.
    Exact-length titles (no longer source) are kept without forcing ``…``.
    """
    text = " ".join((title or "").split())
    if not text:
        return ""
    if max_len <= 1:
        return "…"
    if len(text) <= max_len:
        return text
    return f"{text[: max_len - 1].rstrip()}…"


def repair_legacy_thread_title(title: str | None, *, max_len: int = 40) -> str | None:
    """Rewrite hard-cut titles that hit the cap without an ellipsis.

    Pre-clipping storage truncated at ``max_len`` with no ``…``. New writes
    from :func:`clip_thread_title` always end with ``…`` when shortened.
    Title-repair migration and optional repo helpers use this.

    Legitimate full-length titles of exactly ``max_len`` without ellipsis are
    indistinguishable and get the same rewrite once during migration — rare.
    """
    if title is None:
        return None
    text = " ".join(title.split())
    if not text:
        return None
    if text.endswith("…") or text.endswith("..."):
        fixed = clip_thread_title(text, max_len=max_len)
        return fixed or None
    if len(text) == max_len:
        return f"{text[: max_len - 1].rstrip()}…"
    fixed = clip_thread_title(text, max_len=max_len)
    return fixed or None


def repair_all_legacy_thread_titles(db: DatabasePool) -> int:
    """Persist :func:`repair_legacy_thread_title` for every row. Returns update count."""
    updated = 0
    with db.transaction() as conn:
        rows = conn.execute(
            "SELECT thread_id, title FROM threads WHERE title IS NOT NULL"
        ).fetchall()
        for r in rows:
            thread_id = str(r["thread_id"])
            title = r["title"]
            fixed = repair_legacy_thread_title(title if isinstance(title, str) else str(title))
            if fixed is not None and fixed != title:
                conn.execute(
                    "UPDATE threads SET title = ? WHERE thread_id = ?",
                    (fixed, thread_id),
                )
                updated += 1
    return updated


class ThreadRepo:
    def __init__(self, db: DatabasePool) -> None:
        self._db = db

    def insert(
        self,
        *,
        thread_id: str,
        agent_id: str,
        user_id: int,
        channel_type: str,
        session_key: str,
        title: str | None = None,
        last_active: int | None = None,
        side_chat: bool = False,
        source_thread_id: str | None = None,
        copied_messages: int = 0,
        expires_at: int | None = None,
    ) -> None:
        ts = now_ts()
        with self._db.transaction() as conn:
            conn.execute(
                "INSERT INTO threads(thread_id, agent_id, user_id, channel_type, "
                "session_key, title, last_active, created_at, side_chat, source_thread_id, "
                "copied_messages, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    thread_id,
                    agent_id,
                    user_id,
                    channel_type,
                    session_key,
                    clip_thread_title(title) if title else None,
                    ts if last_active is None else last_active,
                    ts,
                    bool_int(side_chat),
                    source_thread_id,
                    copied_messages,
                    expires_at,
                ),
            )
            conn.execute(
                "INSERT INTO thread_history_projection(thread_id, status, updated_at, error) "
                "VALUES (?, 'ready', ?, NULL) ON CONFLICT(thread_id) DO NOTHING",
                (thread_id, ts),
            )

    def get(self, thread_id: str) -> ThreadRow | None:
        with self._db.connect() as conn:
            r = conn.execute("SELECT * FROM threads WHERE thread_id = ?", (thread_id,)).fetchone()
        return ThreadRow.from_row(r) if r else None

    def list_ids_for_agent(self, agent_id: str) -> set[str]:
        """Every thread id stored for ``agent_id``, with no row cap."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT thread_id FROM threads WHERE agent_id = ?",
                (agent_id,),
            ).fetchall()
        return {str(row["thread_id"]) for row in rows}

    def list_for_user(self, user_id: int) -> list[tuple[str, str]]:
        """``(agent_id, thread_id)`` pairs owned by ``user_id``."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT agent_id, thread_id FROM threads WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        return [(str(row["agent_id"]), str(row["thread_id"])) for row in rows]

    def latest_user_activity(self, agent_id: str) -> int | None:
        """Latest thread touch for ``agent_id``, ignoring empty threads.

        ``last_active`` of 0 means the thread has no turns yet. Proactive care
        uses this as the idle clock; the scheduler separately ignores a touch
        that is only our own care push.
        """
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT MAX(last_active) FROM threads WHERE agent_id = ? AND last_active > 0",
                (agent_id,),
            ).fetchone()
        if row is None or row[0] is None:
            return None
        return int(row[0])

    def latest_activity_by_agent(self, user_id: int, agent_ids: list[str]) -> dict[str, int]:
        """Latest own-thread touch per agent.

        ``last_active`` of 0 means the thread has no turns yet, so those rows
        are ignored. Another user's threads on a shared expert do not count.
        """
        if not agent_ids:
            return {}
        placeholders = sql_in_placeholders(len(agent_ids))
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT agent_id, MAX(last_active) AS last_active FROM threads "
                f"WHERE user_id = ? AND last_active > 0 AND agent_id IN ({placeholders}) "
                "GROUP BY agent_id",
                (user_id, *agent_ids),
            ).fetchall()
        return {str(row["agent_id"]): int(row["last_active"]) for row in rows}

    def list_by_agent(self, *, agent_id: str, limit: int = 50) -> list[ThreadRow]:
        # last_active=0 is "no turns yet" (has_messages sentinel). Fall back to
        # created_at so brand-new empty threads sort to the top of the sidebar
        # instead of sinking below every previously active chat.
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM threads WHERE agent_id = ? AND expires_at IS NULL "
                "ORDER BY pinned DESC, "
                "CASE WHEN last_active > 0 THEN last_active ELSE created_at END DESC, "
                "thread_id DESC LIMIT ?",
                (agent_id, limit),
            ).fetchall()
        return map_rows(rows, ThreadRow)

    def list_by_agent_user(
        self, *, agent_id: str, user_id: int, limit: int = 50
    ) -> list[ThreadRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM threads WHERE agent_id = ? AND user_id = ? AND expires_at IS NULL "
                "ORDER BY pinned DESC, "
                "CASE WHEN last_active > 0 THEN last_active ELSE created_at END DESC, "
                "thread_id DESC LIMIT ?",
                (agent_id, user_id, limit),
            ).fetchall()
        return map_rows(rows, ThreadRow)

    def list_visible(self, *, agent_id: str, user_id: int, limit: int = 50) -> list[ThreadRow]:
        """Own threads plus conversations contributed to this shared expert."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM threads WHERE agent_id = ? AND expires_at IS NULL "
                "AND (user_id = ? OR (contributed = 1 AND side_chat = 0)) "
                "ORDER BY pinned DESC, "
                "CASE WHEN last_active > 0 THEN last_active ELSE created_at END DESC, "
                "thread_id DESC LIMIT ?",
                (agent_id, user_id, limit),
            ).fetchall()
        return map_rows(rows, ThreadRow)

    def list_visible_for_agents(
        self,
        *,
        agent_ids: list[str],
        user_id: int,
        query: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ThreadRow], bool]:
        """Page visible conversations across an authorized roster; search titles literally."""
        if not agent_ids:
            return [], False
        limit = max(1, limit)
        placeholders = sql_in_placeholders(len(agent_ids))
        conditions = (
            f"agent_id IN ({placeholders}) AND expires_at IS NULL "
            "AND (user_id = ? OR (contributed = 1 AND side_chat = 0))"
        )
        params: list[str | int] = [*agent_ids, user_id]
        if query:
            escaped = query.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            conditions += " AND LOWER(COALESCE(title, '')) LIKE ? ESCAPE '\\'"
            params.append(f"%{escaped}%")
        params.extend((limit + 1, max(0, offset)))
        with self._db.connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM threads WHERE {conditions} "  # noqa: S608 - fixed SQL and placeholders
                "ORDER BY pinned DESC, "
                "CASE WHEN last_active > 0 THEN last_active ELSE created_at END DESC, "
                "thread_id DESC LIMIT ? OFFSET ?",
                tuple(params),
            ).fetchall()
        return map_rows(rows[:limit], ThreadRow), len(rows) > limit

    def persist_side_chat(self, thread_id: str, *, now: int, title: str) -> bool:
        """Atomically name and save; retries preserve saved titles, including user edits."""
        with self._db.transaction() as conn:
            result = conn.execute(
                "UPDATE threads SET title = CASE WHEN expires_at IS NULL THEN title ELSE ? END, "
                "expires_at = NULL WHERE thread_id = ? AND side_chat = 1 "
                "AND gc_claimed_at IS NULL AND (expires_at IS NULL OR expires_at > ?)",
                (clip_thread_title(title), thread_id, now),
            )
            return bool(result.rowcount == 1)

    def expired_side_chats(self, *, now: int, limit: int = 50) -> list[ThreadRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM threads WHERE side_chat = 1 AND expires_at <= ? "
                "ORDER BY expires_at LIMIT ?",
                (now, limit),
            ).fetchall()
        return map_rows(rows, ThreadRow)

    def claim_temporary_side_chat(self, thread_id: str, *, now: int) -> bool:
        """Claim an unpersisted side chat for an explicit discard."""
        with self._db.transaction() as conn:
            result = conn.execute(
                "UPDATE threads SET gc_claimed_at = ? WHERE thread_id = ? "
                "AND side_chat = 1 AND expires_at IS NOT NULL AND gc_claimed_at IS NULL",
                (now, thread_id),
            )
            return bool(result.rowcount == 1)

    def claim_expired_side_chat(self, thread_id: str, *, now: int) -> bool:
        with self._db.transaction() as conn:
            result = conn.execute(
                "UPDATE threads SET gc_claimed_at = ? WHERE thread_id = ? "
                "AND side_chat = 1 AND expires_at <= ? "
                "AND (gc_claimed_at IS NULL OR gc_claimed_at < ?)",
                (now, thread_id, now, now - 300),
            )
            return bool(result.rowcount == 1)

    def release_side_chat_claim(self, thread_id: str, *, claimed_at: int) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE threads SET gc_claimed_at = NULL WHERE thread_id = ? AND gc_claimed_at = ?",
                (thread_id, claimed_at),
            )

    def set_contributed(self, thread_id: str, contributed: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE threads SET contributed = ? WHERE thread_id = ?",
                (bool_int(contributed), thread_id),
            )

    def list_by_session(self, *, session_key: str, limit: int = 50) -> list[ThreadRow]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM threads WHERE session_key = ? AND expires_at IS NULL "
                "ORDER BY "
                "CASE WHEN last_active > 0 THEN last_active ELSE created_at END DESC, "
                "thread_id DESC LIMIT ?",
                (session_key, limit),
            ).fetchall()
        return map_rows(rows, ThreadRow)

    def latest_active_for_session(self, *, session_key: str) -> ThreadRow | None:
        """Newest conversation on this channel session that already has a turn.

        ``last_active`` of 0 is an empty thread. A blank chat created later must
        not hide the conversation the user last spoke in.
        """
        with self._db.connect() as conn:
            row = conn.execute(
                "SELECT * FROM threads WHERE session_key = ? AND last_active > 0 AND expires_at IS NULL "
                "ORDER BY last_active DESC, thread_id DESC LIMIT 1",
                (session_key,),
            ).fetchone()
        return ThreadRow.from_row(row) if row else None

    def set_title_if_null(self, thread_id: str, title: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE threads SET title = ? WHERE thread_id = ? AND title IS NULL",
                (clip_thread_title(title), thread_id),
            )

    def update_title(self, thread_id: str, title: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE threads SET title = ? WHERE thread_id = ?",
                (clip_thread_title(title), thread_id),
            )

    def set_pinned(self, thread_id: str, pinned: bool) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE threads SET pinned = ? WHERE thread_id = ?",
                (bool_int(pinned), thread_id),
            )

    def update_composer(
        self,
        thread_id: str,
        *,
        model_ref: str | None | object = ...,
        reasoning_mode: str | None | object = ...,
        reasoning_effort: str | None | object = ...,
        conversation_mode: str | None | object = ...,
        pending_plan_path: str | None | object = ...,
        hitl_policy: str | None | object = ...,
    ) -> None:
        fields: list[str] = []
        params: list[object] = []
        for column, value in (
            ("model_ref", model_ref),
            ("reasoning_mode", reasoning_mode),
            ("reasoning_effort", reasoning_effort),
            ("conversation_mode", conversation_mode),
            ("pending_plan_path", pending_plan_path),
            ("hitl_policy", hitl_policy),
        ):
            if value is ...:
                continue
            fields.append(f"{column} = ?")
            params.append(value)
        if not fields:
            return
        params.append(thread_id)
        with self._db.transaction() as conn:
            conn.execute(
                f"UPDATE threads SET {', '.join(fields)} WHERE thread_id = ?",
                params,
            )

    def touch_last_active(self, thread_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute(
                "UPDATE threads SET last_active = ? WHERE thread_id = ?",
                (now_ts(), thread_id),
            )

    def append_artifacts(
        self,
        thread_id: str,
        paths: Sequence[str],
        *,
        agent_id: str = "",
    ) -> None:
        aid = (agent_id or "").strip()
        incoming = [
            ThreadArtifact(path=p.strip(), agent_id=aid)
            for p in paths
            if isinstance(p, str) and p.strip()
        ]
        if not incoming:
            return
        with self._db.transaction() as conn:
            row = conn.execute(
                "SELECT artifacts FROM threads WHERE thread_id = ?",
                (thread_id,),
            ).fetchone()
            if row is None:
                return
            current = parse_thread_artifacts(row["artifacts"])
            merged = merge_thread_artifacts(current, incoming)
            if merged == current:
                return
            conn.execute(
                "UPDATE threads SET artifacts = ? WHERE thread_id = ?",
                (
                    json.dumps(serialize_thread_artifacts(merged), ensure_ascii=False),
                    thread_id,
                ),
            )

    def delete(self, thread_id: str) -> None:
        with self._db.transaction() as conn:
            conn.execute("DELETE FROM threads WHERE thread_id = ?", (thread_id,))
