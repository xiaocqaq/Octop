from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from octop.infra.db.migrate import run_migrations
from octop.infra.db.pool import SqlitePool
from octop.infra.db.repos.agents import AgentRepo
from octop.infra.db.repos.thread_messages import ThreadMessageInput, ThreadMessageRepo
from octop.infra.db.repos.threads import ThreadRepo
from octop.infra.db.repos.users import UserRepo


@pytest.fixture
def messages(tmp_path: Path) -> Iterator[ThreadMessageRepo]:
    db = SqlitePool(tmp_path / "octop.db")
    run_migrations(db)
    user_id = UserRepo(db).create(username="owner", password_hash="hash", role="user")
    AgentRepo(db).create(agent_id="agent", user_id=user_id, name="Agent")
    for thread_id in ("thread", "other"):
        ThreadRepo(db).insert(
            thread_id=thread_id,
            agent_id="agent",
            user_id=user_id,
            channel_type="dashboard",
            session_key=thread_id,
            last_active=0,
        )
    try:
        yield ThreadMessageRepo(db)
    finally:
        db.close()


def _append(messages: ThreadMessageRepo, roles: list[str], thread_id: str = "thread") -> None:
    inserted = messages.append_if_ready(
        thread_id,
        [
            ThreadMessageInput(
                message_id=None,
                role=role,
                message_json=json.dumps({"role": role, "content": f"evidence-{index}"}),
                created_at=1,
            )
            for index, role in enumerate(roles)
        ],
    )
    assert inserted == len(roles)


def test_default_page_returns_five_user_rounds_including_all_tools(
    messages: ThreadMessageRepo,
) -> None:
    roles = ["system"]
    for index in range(7):
        roles.extend(
            ["human" if index % 2 else "user", "ai", "tool", "tool", "assistant", "system"]
        )
    _append(messages, roles)
    _append(messages, ["human", "tool"], thread_id="other")

    recent, more = messages.turn_page("thread")
    expected = [seq for seq, role in enumerate(roles, 1) if seq >= 14 and role != "system"]
    assert [row.seq for row in recent] == expected
    assert sum(row.role == "tool" for row in recent) == 10
    assert more is True

    older, older_more = messages.turn_page("thread", before_seq=recent[0].seq)
    assert [row.seq for row in older] == [2, 3, 4, 5, 6, 8, 9, 10, 11, 12]
    assert older_more is False


def test_message_limit_pages_through_tools_without_skipping_within_a_round(
    messages: ThreadMessageRepo,
) -> None:
    _append(messages, ["human", "ai", "user", *(["tool"] * 8), "assistant"])

    first, first_more = messages.turn_page("thread", rounds=1, limit=4)
    second, second_more = messages.turn_page("thread", rounds=1, limit=4, before_seq=first[0].seq)
    third, third_more = messages.turn_page("thread", rounds=1, limit=4, before_seq=second[0].seq)
    fourth, fourth_more = messages.turn_page("thread", rounds=1, limit=4, before_seq=third[0].seq)

    assert [[row.seq for row in page] for page in (first, second, third, fourth)] == [
        [9, 10, 11, 12],
        [5, 6, 7, 8],
        [3, 4],
        [1, 2],
    ]
    assert [first_more, second_more, third_more, fourth_more] == [True, True, True, False]
    assert [row.seq for page in (fourth, third, second, first) for row in page] == list(
        range(1, 13)
    )


def test_cursor_inside_round_counts_its_remaining_earlier_messages_as_one_round(
    messages: ThreadMessageRepo,
) -> None:
    _append(messages, ["human", "ai", "user", "tool", "tool", "ai", "human", "ai"])

    page, more = messages.turn_page("thread", rounds=2, before_seq=5)

    assert [row.seq for row in page] == [1, 2, 3, 4]
    assert more is False


def test_seq_cursor_is_stable_when_new_rounds_are_appended(messages: ThreadMessageRepo) -> None:
    _append(messages, ["human", "ai"] * 7)
    first, more = messages.turn_page("thread", rounds=2)
    assert [row.seq for row in first] == [11, 12, 13, 14]
    assert more is True
    _append(messages, ["user", "tool", "assistant"])

    second, second_more = messages.turn_page("thread", rounds=2, before_seq=first[0].seq)

    assert [row.seq for row in second] == [7, 8, 9, 10]
    assert second_more is True


def test_history_without_user_messages_can_still_be_paged(messages: ThreadMessageRepo) -> None:
    _append(messages, ["system", "assistant", "tool", "system", "ai"])

    page, more = messages.turn_page("thread", limit=2)
    assert [row.seq for row in page] == [3, 5]
    assert more is True
    older, older_more = messages.turn_page("thread", before_seq=page[0].seq, limit=2)
    assert [row.seq for row in older] == [2]
    assert older_more is False


def test_empty_or_system_only_history_has_no_more_pages(messages: ThreadMessageRepo) -> None:
    assert messages.turn_page("thread") == ([], False)
    _append(messages, ["system", "system"])
    assert messages.turn_page("thread") == ([], False)
    assert messages.turn_page("missing") == ([], False)
