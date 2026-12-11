from uuid import UUID

from fastapi import HTTPException
from sqlalchemy.orm import Session

from core.db import safe_commit

from ..models import KanbanState, MtRequest, MtTeam, MtTeamMember
from ..schemas import TeamCreate, TeamDashboardCard, TeamResponse, TeamUpdate


def _get_or_404(db: Session, team_id: UUID, *, company_id: UUID) -> MtTeam:
    team = (
        db.query(MtTeam)
        .filter(MtTeam.id == team_id, MtTeam.company_id == company_id)
        .first()
    )
    if team is None:
        raise HTTPException(status_code=404, detail="Maintenance team not found.")
    return team


def _to_response(team: MtTeam) -> TeamResponse:
    return TeamResponse(
        id=team.id,
        name=team.name,
        active=team.active,
        color=team.color,
        member_ids=[m.user_id for m in team.members],
    )


def _sync_members(db: Session, team: MtTeam, member_ids: list[UUID]) -> None:
    db.query(MtTeamMember).filter(MtTeamMember.team_id == team.id).delete()
    for user_id in dict.fromkeys(member_ids):
        db.add(
            MtTeamMember(team_id=team.id, user_id=user_id, company_id=team.company_id)
        )


def list_teams(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[TeamResponse]:
    query = db.query(MtTeam).filter(MtTeam.company_id == company_id)
    if not include_inactive:
        query = query.filter(MtTeam.active.is_(True))
    teams = query.order_by(MtTeam.name.asc()).all()
    return [_to_response(t) for t in teams]


def get_team(db: Session, team_id: UUID, *, company_id: UUID) -> TeamResponse:
    return _to_response(_get_or_404(db, team_id, company_id=company_id))


def create_team(db: Session, data: TeamCreate, *, company_id: UUID) -> TeamResponse:
    team = MtTeam(
        name=data.name, active=data.active, color=data.color, company_id=company_id
    )
    db.add(team)
    db.flush()
    _sync_members(db, team, data.member_ids)
    safe_commit(db)
    db.refresh(team)
    return _to_response(team)


def update_team(
    db: Session, team_id: UUID, data: TeamUpdate, *, company_id: UUID
) -> TeamResponse:
    team = _get_or_404(db, team_id, company_id=company_id)
    updates = data.model_dump(exclude_unset=True, exclude={"member_ids"})
    for key, value in updates.items():
        setattr(team, key, value)
    if data.member_ids is not None:
        _sync_members(db, team, data.member_ids)
    safe_commit(db)
    db.refresh(team)
    return _to_response(team)


def delete_team(db: Session, team_id: UUID, *, company_id: UUID) -> None:
    team = _get_or_404(db, team_id, company_id=company_id)
    in_use = (
        db.query(MtRequest.id).filter(MtRequest.maintenance_team_id == team_id).first()
        is not None
    )
    if in_use:
        raise HTTPException(
            status_code=409,
            detail="You cannot delete a team that has maintenance requests assigned to it.",
        )
    db.delete(team)
    safe_commit(db)


def dashboard(db: Session, *, company_id: UUID) -> list[TeamDashboardCard]:
    """One card per active team, counting its own OPEN (stage not done)
    requests. Not stored — read-time aggregation over a handful of teams."""
    from .requests import _open_requests_query

    teams = (
        db.query(MtTeam)
        .filter(MtTeam.company_id == company_id, MtTeam.active.is_(True))
        .order_by(MtTeam.name.asc())
        .all()
    )
    cards = []
    for team in teams:
        open_q = _open_requests_query(db, company_id=company_id).filter(
            MtRequest.maintenance_team_id == team.id
        )
        cards.append(
            TeamDashboardCard(
                team=_to_response(team),
                todo_request_count=open_q.count(),
                scheduled_count=open_q.filter(
                    MtRequest.schedule_date.isnot(None)
                ).count(),
                high_priority_count=open_q.filter(MtRequest.priority == 3).count(),
                blocked_count=open_q.filter(
                    MtRequest.kanban_state == KanbanState.blocked
                ).count(),
                unscheduled_count=open_q.filter(
                    MtRequest.schedule_date.is_(None)
                ).count(),
            )
        )
    return cards
