"""Live team membership and conversation authorization shared by tools and jobs."""

from __future__ import annotations

from typing import Any

from langchain_core.tools import ToolException

from octop.i18n import tr
from octop.infra.agents.teams.service import TeamService, is_team_agent
from octop.infra.db.repos.threads import ThreadRow
from octop.infra.db.services import RepoBundle
from octop.infra.gateway.threads import thread_visible_to
from octop.infra.users.groups import expert_visible_to
from octop.infra.utils.locale import Locale, locale_from_user_row


def team_scope(
    repos: RepoBundle,
    teams: TeamService,
    host_agent_id: str,
    user_id: Any,
    member_agent_id: str | None = None,
) -> tuple[int, Locale, list[str]]:
    try:
        uid = int(user_id or 0) if not isinstance(user_id, bool) else 0
    except (ValueError, TypeError):
        uid = 0
    user = repos.user_repo.get(uid) if uid > 0 else None
    locale = locale_from_user_row(user)
    host = repos.agent_repo.get(host_agent_id)
    admin = user is not None and user.role == "admin"
    if (
        user is None
        or user.disabled
        or not is_team_agent(host)
        or not expert_visible_to(repos, host, user_id=uid, is_admin=admin)
    ):
        raise ToolException(tr("teams.history_forbidden", locale))
    ids = []
    for member_id in teams.member_ids(host_agent_id):
        member = repos.agent_repo.get(member_id)
        if (
            member is not None
            and not is_team_agent(member)
            and expert_visible_to(repos, member, user_id=uid, is_admin=admin)
        ):
            ids.append(member_id)
    if member_agent_id is not None:
        if member_agent_id not in ids:
            raise ToolException(tr("teams.history_forbidden", locale))
        ids = [member_agent_id]
    return uid, locale, ids


def require_team_thread(
    repos: RepoBundle,
    teams: TeamService,
    host_agent_id: str,
    user_id: Any,
    thread_id: str,
) -> tuple[ThreadRow, Locale]:
    uid, locale, ids = team_scope(repos, teams, host_agent_id, user_id)
    row = repos.thread_repo.get(thread_id)
    if (
        row is None
        or row.agent_id not in ids
        or row.expires_at is not None
        or not thread_visible_to(row, uid)
    ):
        raise ToolException(tr("teams.history_forbidden", locale))
    return row, locale
