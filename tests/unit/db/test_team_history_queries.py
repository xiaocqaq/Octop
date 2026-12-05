from __future__ import annotations

import json
from pathlib import Path

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.agents import AgentRepo
from octop.infra.db.repos.thread_messages import ThreadMessageInput, ThreadMessageRepo
from octop.infra.db.repos.threads import ThreadRepo
from octop.infra.db.repos.users import UserRepo


def _repos(tmp_path: Path) -> tuple[SqlitePool, ThreadRepo, ThreadMessageRepo]:
    db = SqlitePool(tmp_path / "octop.db")
    run_migrations(db)
    users = UserRepo(db)
    users.create(username="owner", password_hash="hash", role="user")
    users.create(username="peer", password_hash="hash", role="user")
    agents = AgentRepo(db)
    for agent_id in ("a", "b", "outside"):
        agents.create(agent_id=agent_id, user_id=1, name=agent_id)
    return db, ThreadRepo(db), ThreadMessageRepo(db)


def _thread(
    threads: ThreadRepo,
    thread_id: str,
    *,
    agent_id: str = "a",
    user_id: int = 1,
    title: str | None = None,
    last_active: int = 1,
    contributed: bool = False,
    side_chat: bool = False,
    expires_at: int | None = None,
) -> None:
    threads.insert(
        thread_id=thread_id,
        agent_id=agent_id,
        user_id=user_id,
        title=title,
        last_active=last_active,
        channel_type="dashboard",
        session_key=thread_id,
        side_chat=side_chat,
        expires_at=expires_at,
    )
    if contributed:
        threads.set_contributed(thread_id, True)


def _message(
    messages: ThreadMessageRepo,
    thread_id: str,
    content: str,
    *,
    role: str = "human",
    created_at: int = 1,
    ensure_ascii: bool = False,
) -> None:
    messages.append_if_ready(
        thread_id,
        [
            ThreadMessageInput(
                message_id=None,
                role=role,
                message_json=json.dumps(
                    {"type": role, "data": {"content": content}}, ensure_ascii=ensure_ascii
                ),
                created_at=created_at,
            )
        ],
    )


def test_list_visible_roster_pages_past_fifty(tmp_path: Path) -> None:
    _db, threads, _messages = _repos(tmp_path)
    for index in range(61):
        _thread(
            threads,
            f"thread-{index:02d}",
            agent_id="a" if index % 2 else "b",
            last_active=index + 1,
        )
    threads.set_pinned("thread-00", True)

    first, first_more = threads.list_visible_for_agents(agent_ids=["a", "b"], user_id=1)
    second, second_more = threads.list_visible_for_agents(
        agent_ids=["a", "b"], user_id=1, offset=50
    )
    exhausted, exhausted_more = threads.list_visible_for_agents(
        agent_ids=["a", "b"], user_id=1, offset=61
    )

    expected = ["thread-00", *(f"thread-{index:02d}" for index in range(60, 0, -1))]
    assert [row.thread_id for row in first + second] == expected
    assert len(first) == 50 and len(second) == 11
    assert first_more is True and second_more is False
    assert exhausted == [] and exhausted_more is False


def test_list_search_and_unready_count_share_visibility(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    _thread(threads, "own")
    _thread(threads, "shared", agent_id="b", user_id=2, contributed=True)
    _thread(threads, "private", user_id=2)
    _thread(threads, "peer-side", user_id=2, contributed=True, side_chat=True)
    _thread(threads, "own-saved-side", side_chat=True)
    _thread(threads, "temporary", side_chat=True, expires_at=4_000_000_000)
    _thread(threads, "expired", side_chat=True, expires_at=1)
    _thread(threads, "outside", agent_id="outside")
    ids = (
        "own",
        "shared",
        "private",
        "peer-side",
        "own-saved-side",
        "temporary",
        "expired",
        "outside",
    )
    for thread_id in ids:
        _message(messages, thread_id, "needle")

    visible, _ = threads.list_visible_for_agents(agent_ids=["a", "b"], user_id=1)
    found, more = messages.search_visible_for_agents(
        agent_ids=["a", "b"], user_id=1, query="needle"
    )
    expected = {"own", "shared", "own-saved-side"}
    assert {row.thread_id for row in visible} == expected
    assert {row["thread_id"] for row in found} == expected
    assert more is False
    for thread_id in ids:
        messages.mark_projection(thread_id, "pending")
    assert messages.count_unready_visible_for_agents(agent_ids=["a", "b"], user_id=1) == 3


@pytest.mark.parametrize("query", ["mixed", "100%", "a_b", "\\"])
def test_title_and_message_queries_are_literal(tmp_path: Path, query: str) -> None:
    _db, threads, messages = _repos(tmp_path)
    literal = "MiXeD 100% A_B " + "\\"
    _thread(threads, "literal", title=literal)
    _thread(threads, "decoy", title="other 1000 AXB")
    _message(messages, "literal", literal)
    _message(messages, "decoy", "other 1000 AXB")

    listed, list_more = threads.list_visible_for_agents(
        agent_ids=["a"], user_id=1, query=query
    )
    found, search_more = messages.search_visible_for_agents(
        agent_ids=["a"], user_id=1, query=query
    )

    assert [row.thread_id for row in listed] == ["literal"]
    assert [row["thread_id"] for row in found] == ["literal"]
    assert list_more is False and search_more is False


@pytest.mark.parametrize("ensure_ascii", [False, True])
@pytest.mark.parametrize(
    "query",
    [
        'say "hello"',
        r"C:\Users\team\notes.md",
        "first\nsecond",
        "中文会话",
        "部署 🚀",
    ],
)
def test_message_search_matches_serialized_content(
    tmp_path: Path, query: str, ensure_ascii: bool
) -> None:
    _db, threads, messages = _repos(tmp_path)
    _thread(threads, "literal")
    _thread(threads, "decoy")
    _message(messages, "literal", query, ensure_ascii=ensure_ascii)
    _message(messages, "decoy", "unrelated content", ensure_ascii=ensure_ascii)

    found, more = messages.search_visible_for_agents(
        agent_ids=["a"], user_id=1, query=query
    )

    assert [row["thread_id"] for row in found] == ["literal"]
    assert more is False
    encoded_query = json.dumps(query, ensure_ascii=ensure_ascii)[1:-1]
    encoded_found, encoded_more = messages.search_visible_for_agents(
        agent_ids=["a"], user_id=1, query=encoded_query
    )
    assert [row["thread_id"] for row in encoded_found] == ["literal"]
    assert encoded_more is False


def test_serialized_search_variants_preserve_scope_and_projection_gate(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    _thread(threads, "visible")
    _thread(threads, "private", user_id=2)
    _thread(threads, "outside", agent_id="outside")
    _thread(threads, "pending")
    query = 'say "hello"'
    for thread_id in ("visible", "private", "outside", "pending"):
        _message(messages, thread_id, query)
    messages.mark_projection("pending", "pending")

    found, more = messages.search_visible_for_agents(
        agent_ids=["a"], user_id=1, query=query
    )

    assert [row["thread_id"] for row in found] == ["visible"]
    assert more is False


def test_message_search_pages_across_threads(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    _thread(threads, "first", title="First")
    _thread(threads, "second", agent_id="b", title="Second")
    for index in range(57):
        _message(
            messages,
            "first" if index % 2 else "second",
            f"needle {index}",
            created_at=index,
        )

    pages = [
        messages.search_visible_for_agents(
            agent_ids=["a", "b"], user_id=1, query="NEEDLE", offset=offset
        )
        for offset in (0, 20, 40, 60)
    ]
    found = [row for rows, _ in pages for row in rows]
    assert [row["created_at"] for row in found] == list(range(56, -1, -1))
    assert [more for _, more in pages] == [True, True, False, False]
    assert set(found[0]) == {
        "thread_id",
        "agent_id",
        "title",
        "seq",
        "role",
        "message_json",
        "created_at",
    }


def test_search_skips_unpublished_projections_and_system_messages(tmp_path: Path) -> None:
    db, threads, messages = _repos(tmp_path)
    for status in ("ready", "pending", "queued", "running", "failed", "missing"):
        _thread(threads, status)
        _message(messages, status, "needle")
        if status == "missing":
            with db.transaction() as conn:
                conn.execute(
                    "DELETE FROM thread_history_projection WHERE thread_id = ?", (status,)
                )
        else:
            messages.mark_projection(status, status)
    _message(messages, "ready", "needle internal instructions", role="system")

    found, more = messages.search_visible_for_agents(
        agent_ids=["a"], user_id=1, query="needle"
    )

    assert [(row["thread_id"], row["role"]) for row in found] == [("ready", "human")]
    assert more is False
    assert messages.count_unready_visible_for_agents(agent_ids=["a"], user_id=1) == 5


def test_empty_scope_and_empty_search_do_not_match_everything(tmp_path: Path) -> None:
    _db, threads, messages = _repos(tmp_path)
    _thread(threads, "own")
    _message(messages, "own", "needle")

    assert threads.list_visible_for_agents(agent_ids=[], user_id=1) == ([], False)
    assert messages.search_visible_for_agents(agent_ids=[], user_id=1, query="needle") == (
        [],
        False,
    )
    assert messages.search_visible_for_agents(agent_ids=["a"], user_id=1, query="") == (
        [],
        False,
    )
    assert messages.count_unready_visible_for_agents(agent_ids=[], user_id=1) == 0
