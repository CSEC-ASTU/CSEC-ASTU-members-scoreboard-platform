from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select, update
from sqlalchemy.orm import selectinload

from app.core.permissions import has_permission, is_club_wide_officer
from app.core.rate_limit import RateLimiter
from app.dependencies import AppSettings, DbSession, RequireUser
from app.models import Division, Member, PointEvent, Task
from app.models.attendance_session import AttendanceSession
from app.models.enums import MemberRole, PointEventStatus, PointEventType
from app.schemas import (
    AttendanceSessionCreate,
    AttendanceSessionOut,
    ManualAttendanceMarkRequest,
    PointEventOut,
)
from app.services.attendance_analytics import get_attendance_matrix
from app.services.settings import get_current_academic_year
from app.services.telegram import notify_bot

router = APIRouter()


def _check_session_authority(user, target_division_id: UUID | None) -> None:
    member: Member = user.member
    if member.role in {MemberRole.PRESIDENT, MemberRole.VICE_PRESIDENT} or is_club_wide_officer(member):
        return

    if target_division_id is None:
        if not has_permission(user.permissions, "approve_task"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only executive officers can generate club-wide attendance sessions.",
            )
        return

    if member.role == MemberRole.DIVISION_HEAD:
        if target_division_id != member.division_id and target_division_id != member.secondary_division_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Division Heads can only generate attendance codes for their own division.",
            )
        return

    if has_permission(user.permissions, "approve_task", division_id=target_division_id) or has_permission(
        user.permissions, "cbd_head", division_id=target_division_id
    ):
        return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="You do not have permission to generate attendance session codes.",
    )


@router.post("", response_model=AttendanceSessionOut, status_code=status.HTTP_201_CREATED, dependencies=[Depends(RateLimiter(times=6, seconds=300))])
async def create_attendance_session(
    db: DbSession,
    user: RequireUser,
    data: AttendanceSessionCreate,
) -> AttendanceSessionOut:
    task = await db.get(Task, data.task_id)
    if not task or not task.active:
        raise HTTPException(status_code=404, detail="Task not found or inactive")

    # If task has a division bound to it, target that division.
    # Otherwise use explicitly selected division_id (None for Club-wide).
    if task.division_id:
        target_div_id = task.division_id
    else:
        target_div_id = data.division_id

    _check_session_authority(user, target_div_id)

    # Flag 1 & 2: Rotating dynamic 6-digit code with time-bounded expiration
    # Deactivate prior active sessions for this specific task
    await db.execute(
        update(AttendanceSession)
        .where(
            AttendanceSession.task_id == task.id,
            AttendanceSession.is_active.is_(True),
        )
        .values(is_active=False)
    )

    # Cryptographically secure 6-digit numeric PIN
    code = f"{secrets.randbelow(1_000_000):06d}"
    expires_at = datetime.now(UTC) + timedelta(minutes=data.duration_minutes)

    session = AttendanceSession(
        task_id=task.id,
        division_id=target_div_id,
        title=data.title.strip() if data.title and data.title.strip() else None,
        code=code,
        created_by=user.member.id,
        expires_at=expires_at,
        is_active=True,
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)

    # Enrich metadata for output
    division_name = None
    if target_div_id:
        div = await db.get(Division, target_div_id)
        if div:
            division_name = div.name
    else:
        division_name = "Club-wide"

    out = AttendanceSessionOut.model_validate(session)
    out.task_title = session.title or task.title
    out.division_name = division_name
    return out


@router.get("/active", response_model=list[AttendanceSessionOut])
async def list_active_sessions(
    db: DbSession,
    user: RequireUser,
    division_id: UUID | None = None,
) -> list[AttendanceSessionOut]:
    now = datetime.now(UTC)
    q = (
        select(AttendanceSession)
        .options(selectinload(AttendanceSession.task), selectinload(AttendanceSession.division))
        .where(
            AttendanceSession.is_active.is_(True),
            AttendanceSession.expires_at > now,
        )
        .order_by(AttendanceSession.created_at.desc())
    )

    # Scoping for non-executive officers
    member: Member = user.member
    is_exec = member.role in {MemberRole.PRESIDENT, MemberRole.VICE_PRESIDENT} or is_club_wide_officer(member)
    if not is_exec:
        enrolled = {d for d in [member.division_id, member.secondary_division_id] if d is not None}
        if enrolled:
            q = q.where(or_(AttendanceSession.division_id.in_(enrolled), AttendanceSession.division_id.is_(None)))
        else:
            q = q.where(AttendanceSession.division_id.is_(None))

    if division_id is not None:
        q = q.where(AttendanceSession.division_id == division_id)

    res = await db.execute(q)
    sessions = res.scalars().all()

    results: list[AttendanceSessionOut] = []
    for s in sessions:
        out = AttendanceSessionOut.model_validate(s)
        out.task_title = s.title or (s.task.title if s.task else None)
        out.division_name = s.division.name if s.division else "Club-wide"
        can_see_code = (
            is_exec
            or s.created_by == member.id
            or (
                member.role == MemberRole.DIVISION_HEAD
                and s.division_id is not None
                and s.division_id in {member.division_id, member.secondary_division_id}
            )
            or has_permission(user.permissions, "approve_task", division_id=s.division_id)
        )
        if not can_see_code:
            out.code = "••••••"
        results.append(out)
    return results


@router.post("/{session_id}/end", response_model=AttendanceSessionOut)
async def end_attendance_session(
    session_id: UUID,
    db: DbSession,
    user: RequireUser,
) -> AttendanceSessionOut:
    session = await db.get(AttendanceSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Attendance session not found")

    member: Member = user.member
    is_admin = member.role in {MemberRole.PRESIDENT, MemberRole.VICE_PRESIDENT} or is_club_wide_officer(member)
    is_creator = session.created_by == member.id
    is_div_head = member.role == MemberRole.DIVISION_HEAD and member.division_id == session.division_id

    if not (is_admin or is_creator or is_div_head):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You do not have permission to end this session.",
        )

    session.is_active = False
    await db.commit()
    await db.refresh(session)

    task = await db.get(Task, session.task_id)
    division_name = None
    if session.division_id:
        div = await db.get(Division, session.division_id)
        if div:
            division_name = div.name
    else:
        division_name = "Club-wide"

    out = AttendanceSessionOut.model_validate(session)
    out.task_title = session.title or (task.title if task else None)
    out.division_name = division_name
    return out


@router.get("/matrix")
async def get_matrix_data(
    db: DbSession,
    user: RequireUser,
    division_id: UUID | None = Query(None),
    days: int = Query(30, ge=1, le=180),
) -> dict:
    """Generate Notion-style attendance matrix and KPIs.

    - Executive Officers (President, VP, Admins) can query club-wide or any division.
    - Division Heads can query their assigned division(s) or club-wide.
    - Regular Members are strictly restricted on the backend to their own personal record and stats.
    """
    member: Member = user.member
    is_exec = (
        member.role in {MemberRole.PRESIDENT, MemberRole.VICE_PRESIDENT}
        or is_club_wide_officer(member)
        or has_permission(user.permissions, "view_admin_panel")
    )
    is_div_head = member.role == MemberRole.DIVISION_HEAD

    target_member_id: UUID | None = None
    effective_division_id = division_id

    if not (is_exec or is_div_head):
        # Regular Member: Strict backend privacy enforcement.
        # Only query their own personal record; other members' rows are never fetched or leaked.
        target_member_id = member.id
        if effective_division_id:
            member_divs = {d for d in [member.division_id, member.secondary_division_id] if d}
            if effective_division_id not in member_divs:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="You can only view attendance records for your assigned division.",
                )
    elif is_div_head and not is_exec:
        # Division Head: Can view their assigned division(s) or club-wide sessions
        if effective_division_id:
            head_divs = {d for d in [member.division_id, member.secondary_division_id] if d}
            if effective_division_id not in head_divs:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Division Heads can only view the attendance matrix for their own division.",
                )

    return await get_attendance_matrix(
        db,
        division_id=effective_division_id,
        days=days,
        member_id=target_member_id,
    )


@router.post("/{session_id}/manual-mark", response_model=PointEventOut, status_code=status.HTTP_201_CREATED)
async def manual_mark_attendance(
    session_id: UUID,
    data: ManualAttendanceMarkRequest,
    db: DbSession,
    user: RequireUser,
    settings: AppSettings,
) -> PointEventOut:
    """Manually mark a member as attended for a session.

    Strictly restricted to the officer who created the attendance session.
    """
    session = await db.get(AttendanceSession, session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Attendance session not found")

    if session.created_by is None or session.created_by != user.member.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the officer who created this attendance session can manually mark members present.",
        )

    target_member = await db.get(Member, data.member_id)
    if not target_member:
        raise HTTPException(status_code=404, detail="Member not found")
    if not target_member.is_active:
        raise HTTPException(status_code=400, detail="Cannot mark an inactive member present.")

    if session.division_id is not None:
        member_divs = {d for d in [target_member.division_id, target_member.secondary_division_id] if d is not None}
        if session.division_id not in member_divs:
            raise HTTPException(
                status_code=400,
                detail="Member does not belong to this session's division.",
            )

    existing = await db.scalar(
        select(PointEvent).where(
            PointEvent.member_id == target_member.id,
            PointEvent.attendance_session_id == session.id,
            PointEvent.status != PointEventStatus.REJECTED,
        )
    )
    if existing:
        raise HTTPException(
            status_code=400,
            detail="Member is already marked present for this session.",
        )

    task = await db.get(Task, session.task_id)
    year = await get_current_academic_year(db)
    now = datetime.now(UTC)
    event_division_id = session.division_id or target_member.division_id or target_member.secondary_division_id

    event = PointEvent(
        member_id=target_member.id,
        task_id=session.task_id,
        division_id=event_division_id,
        attendance_session_id=session.id,
        event_type=PointEventType.CLAIM,
        points_delta=task.base_points if task else 0,
        reason=f"Manual attendance: {session.title or (task.title if task else 'Session')}",
        status=PointEventStatus.APPROVED,
        approved_by=user.member.id,
        academic_year=year,
        created_at=session.created_at if data.on_time else now,
        decided_at=now,
        decision_reason=f"Manually marked present by {user.member.full_name}",
    )
    db.add(event)
    await db.commit()
    await db.refresh(event)

    notify_bot(settings, event.id)
    return PointEventOut.model_validate(event)


