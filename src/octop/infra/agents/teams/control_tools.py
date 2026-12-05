"""Team host controls that reuse member conversations and the existing inbox."""

from __future__ import annotations

import asyncio
import json
from typing import Annotated, Any, Literal

from langchain_core.tools import StructuredTool, ToolException
from langgraph.config import get_config
from octop_harness.teams.util import derive_peer_thread_id
from pydantic import Field

from octop.i18n import tr
from octop.infra.agents.teams.access import require_team_thread, team_scope
from octop.infra.agents.teams.service import TeamService
from octop.infra.db.services import RepoBundle
from octop.infra.gateway.threads import thread_visible_to
from octop.infra.utils.locale import locale_from_user_row


def build_team_control_tools(
    repos: RepoBundle,
    teams: TeamService,
    *,
    host_agent_id: str,
    registry: Any,
) -> list[StructuredTool]:
    def context(member_agent_id: str | None = None) -> tuple[int, Any, list[str]]:
        cfg = get_config().get("configurable") or {}
        if cfg.get("agent_id") != host_agent_id:
            raise ToolException(tr("teams.history_forbidden", locale_from_user_row(None)))
        return team_scope(repos, teams, host_agent_id, cfg.get("user"), member_agent_id)

    def inbox_team() -> Any:
        team = getattr(getattr(registry, "_harness_manager", None), "team", None)
        if team is None or not team.enabled:
            raise ToolException(tr("teams.control_unavailable", context()[1]))
        return team

    async def team_send_message(
        thread_id: Annotated[str, Field(min_length=1)],
        message: Annotated[str, Field(min_length=1, max_length=20000)],
    ) -> str:
        """Continue an EXISTING member conversation, including an original private chat.

        Discover and read the right thread first; never guess its id. Replies stay in that
        conversation and return to this team automatically. This is asynchronous; queued
        is not completion. Send a focused follow-up with necessary context and criteria.
        """
        uid, locale, _ = await asyncio.to_thread(context)
        row, _ = await asyncio.to_thread(
            require_team_thread, repos, teams, host_agent_id, uid, thread_id
        )
        cfg = get_config().get("configurable") or {}
        room_id = str(cfg.get("thread_id") or "")
        room = await asyncio.to_thread(repos.thread_repo.get, room_id)
        if room is None or room.agent_id != host_agent_id or not thread_visible_to(room, uid):
            raise ToolException(tr("teams.history_forbidden", locale))
        if not message.strip():
            raise ToolException(tr("teams.control_empty_message", locale))
        team = inbox_team()
        result = team.submit_peer(
            from_agent_id=host_agent_id,
            to_agent_id=row.agent_id,
            message=message,
            user_id=uid,
            source_thread_id=room_id,
            metadata={
                "target_thread_id": thread_id,
                "session_key": str(cfg.get("session_key") or room.session_key),
            },
        )
        return json.dumps(
            {
                "thread_id": thread_id,
                "agent_id": row.agent_id,
                "job_id": result.job_id,
                "status": result.status,
            },
            ensure_ascii=False,
        )

    def gateway() -> Any:
        processor = getattr(registry, "_team_processor", None)
        return getattr(getattr(processor, "teams", processor), "_gateway", None)

    def job_thread(job: Any) -> str:
        target = job.metadata.get("target_thread_id")
        return (
            target
            if isinstance(target, str)
            else derive_peer_thread_id(str(job.source_thread_id or ""), job.target_agent_id)
        )

    def member_jobs(member_id: str) -> list[Any]:
        team = getattr(getattr(registry, "_harness_manager", None), "team", None)
        inbox = getattr(team, "inbox", None)
        return (
            [
                job
                for job in inbox.list(target=member_id)
                if job.target_agent_id == member_id and job.status in ("queued", "running")
            ]
            if inbox
            else []
        )

    def require_owner(member_id: str) -> tuple[int, Any, Any]:
        uid, locale, _ = context(member_id)
        member = repos.agent_repo.get(member_id)
        user = repos.user_repo.get(uid)
        if member is None or user is None or (member.user_id != uid and user.role != "admin"):
            raise ToolException(tr("teams.control_owner_required", locale))
        return uid, locale, member

    def cancel_job(job: Any) -> None:
        inbox_team().inbox.cancel(job.id)
        tid = job_thread(job)
        if tid:
            cancel_thread(job.target_agent_id, tid)

    def cancel_thread(member_id: str, thread_id: str, *, user_id: int | None = None) -> None:
        gw = gateway()
        if gw is not None:
            gw.steer.mark_cancelling(thread_id)
            gw.steer.discard(thread_id, reason="turn_cancelled")
        processor = getattr(registry, "_team_processor", None)
        room = getattr(processor, "teams", processor)
        hitl = getattr(processor, "hitl_coordinator", None) or getattr(room, "_hitl", None)
        if hitl is not None:
            hitl.expire_pending_for_thread(thread_id, agent_id=member_id, user_id=user_id)
        cancel_hitl = getattr(room, "cancel_member_hitl", None)
        if callable(cancel_hitl):
            cancel_hitl(thread_id)
        registry.cancel_stream(member_id, thread_id)

    async def team_member_control(
        member_agent_id: str,
        action: Literal["status", "start", "stop", "restart"] = "status",
    ) -> str:
        """Inspect, start, stop or restart a current team member. Global mutations require owner/admin.

        Stop/restart cancels that member's queued team jobs before unloading; historical
        conversations remain intact. Never claim a lifecycle action succeeded before its result.
        """
        uid, locale, _ = await asyncio.to_thread(context, member_agent_id)
        if action != "status":
            await asyncio.to_thread(require_owner, member_agent_id)
            if action in ("stop", "restart"):
                for job in member_jobs(member_agent_id):
                    cancel_job(job)
                await registry.stop(member_agent_id)
            if action in ("start", "restart"):
                await registry.start(member_agent_id)
        row = await asyncio.to_thread(repos.agent_repo.get, member_agent_id)
        user = await asyncio.to_thread(repos.user_repo.get, uid)
        if row is None or user is None or user.disabled:
            raise ToolException(tr("teams.history_forbidden", locale))
        return json.dumps(
            {
                "agent_id": member_agent_id,
                "name": row.name,
                "state": row.last_state,
                "active": registry.is_agent_active(member_agent_id),
                "can_manage": row.user_id == uid or user.role == "admin",
                "jobs": [
                    {"job_id": j.id, "thread_id": job_thread(j), "status": j.status}
                    for j in member_jobs(member_agent_id)
                    if str(j.user_id) == str(uid) and j.source_agent_id == host_agent_id
                ],
                "action": action,
            },
            ensure_ascii=False,
        )

    async def team_thread_control(
        thread_id: str, action: Literal["status", "cancel"] = "status"
    ) -> str:
        """Inspect or cancel the current turn and queued team messages of an existing conversation.

        Cancellation preserves conversation history and does not approve pending tools.
        Read team_read_history afterward to verify progress before sending a follow-up.
        """
        uid, locale, _ = await asyncio.to_thread(context)
        row, _ = await asyncio.to_thread(
            require_team_thread, repos, teams, host_agent_id, uid, thread_id
        )
        gw = gateway()
        state = gw.steer.get_state(thread_id) if gw is not None else None
        jobs = [
            j
            for j in member_jobs(row.agent_id)
            if job_thread(j) == thread_id and str(j.user_id) == str(uid)
        ]
        cancelled = []
        if action == "cancel":
            if state is not None and state.user_id not in (None, uid):
                raise ToolException(tr("teams.control_busy", locale))
            for job in jobs:
                inbox_team().inbox.cancel(job.id)
                cancelled.append(job.id)
            cancel_thread(row.agent_id, thread_id, user_id=uid)
        processor = getattr(registry, "_team_processor", None)
        room = getattr(processor, "teams", processor)
        coordinator = getattr(processor, "hitl_coordinator", None) or getattr(room, "_hitl", None)
        store = getattr(coordinator, "store", None)
        approval_pending = (
            store is not None
            and store.resolve_pending_for_thread(thread_id, agent_id=row.agent_id, user_id=uid)
            is not None
        )
        active = bool(gw is not None and gw.ws_hub.is_turn_active(thread_id)) or any(
            job.status == "running" for job in jobs
        )
        phase = (
            "hitl_paused"
            if approval_pending
            else (
                state.phase
                if state is not None
                else (
                    "running"
                    if active
                    else "queued"
                    if any(job.status == "queued" for job in jobs)
                    else "idle"
                )
            )
        )
        return json.dumps(
            {
                "thread_id": thread_id,
                "agent_id": row.agent_id,
                "phase": phase,
                "active": active,
                "approval_pending": approval_pending,
                "jobs": [{"job_id": j.id, "status": j.status} for j in jobs],
                "cancel_requested": action == "cancel",
                "cancelled_jobs": cancelled,
            },
            ensure_ascii=False,
        )

    async def team_update_member(
        member_agent_id: str,
        name: Annotated[str | None, Field(min_length=1, max_length=100)] = None,
        description: Annotated[str | None, Field(max_length=4000)] = None,
        system_prompt: Annotated[str | None, Field(max_length=30000)] = None,
        default_model: str | None = None,
    ) -> str:
        """Update an owned member's name, description, prompt or default model using normal validation.

        Only change fields the user asked to change. Shared members require their owner/admin.
        The normal deferred reload applies; existing conversations are preserved.
        """
        await asyncio.to_thread(require_owner, member_agent_id)
        updates = {
            key: value
            for key, value in {
                "name": name,
                "description": description,
                "system_prompt": system_prompt,
                "default_model": default_model,
            }.items()
            if value is not None
        }
        if updates:
            await registry.update(member_agent_id, **updates)
        return json.dumps(
            {
                "agent_id": member_agent_id,
                "updated_fields": list(updates),
                "reload": "scheduled" if updates else None,
            },
            ensure_ascii=False,
        )

    return [
        StructuredTool.from_function(coroutine=tool, handle_tool_error=True)
        for tool in (
            team_send_message,
            team_member_control,
            team_thread_control,
            team_update_member,
        )
    ]
