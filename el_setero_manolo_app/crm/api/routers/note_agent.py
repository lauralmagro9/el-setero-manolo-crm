"""Endpoints of the notes agent: what its driver (the scheduled Claude task) calls, and the user's replies.

Flow of a run: POST /claim -> for each note, POST /executions/{id}/tools/{tool} as many times as needed
-> POST /executions/{id}/finish (or /release when the run fails before changing anything).
"""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from .... import enums as e
from .... import schemas as s
from ...services.agents import note_agent as svc
from ...services.agents import note_tools
from ..auth import AuthUser, current_user
from ..deps import get_db

router = APIRouter(prefix="/note-agent", tags=["note-agent"])


def _user_name(user: AuthUser) -> str:
    """Return how a user is recorded as author."""
    return user.email or user.id


@router.get("/tools", response_model=list[s.ToolSpecOut])
def list_tools():
    """List the tools the agent can call, with their level and JSON input schema."""
    return note_tools.tool_specs()


@router.post("/claim", response_model=s.NoteAgentClaimOut)
def claim(
    limit: int | None = Query(default=None, ge=1),
    dry_run: bool = False,
    db: Session = Depends(get_db),
):
    """Claim the pending notes (and the answered ones) for one run; each comes with its execution id."""
    return svc.claim_notes(db, limit=limit, dry_run=dry_run)


@router.post("/executions/{execution_id}/tools/{tool}")
def call_tool(execution_id: uuid.UUID, tool: str, data: s.ToolCallIn, db: Session = Depends(get_db)) -> dict:
    """Run one tool for a claimed note; problems the agent must handle come back as {"error": ...}."""
    return note_tools.execute(db, execution_id, tool, data.input, data.reasoning)


@router.post("/executions/{execution_id}/finish", response_model=s.NoteAgentFinishOut)
def finish(execution_id: uuid.UUID, data: s.NoteAgentFinishIn, db: Session = Depends(get_db)):
    """Close a run with the agent's summary; the note ends processed or waiting for an answer."""
    return svc.finish_note(db, execution_id, data.summary)


@router.post("/executions/{execution_id}/release", response_model=s.NoteAgentFinishOut)
def release(execution_id: uuid.UUID, data: s.NoteAgentReleaseIn, db: Session = Depends(get_db)):
    """Give a note back untouched (only while the run has not changed anything)."""
    return svc.release_note(db, execution_id, data.reason)


@router.post("/notes/{interaction_id}/answer", response_model=s.InteractionOut)
def answer(interaction_id: uuid.UUID, data: s.NoteAnswerIn, db: Session = Depends(get_db)):
    """Answer the agent's question about a note; the next run takes the note again."""
    return svc.answer_question(db, interaction_id, data.answer)


@router.post("/proposals/{proposal_id}/apply", status_code=204)
def apply_proposal(proposal_id: uuid.UUID, db: Session = Depends(get_db), user: AuthUser = Depends(current_user)):
    """Apply an action the agent proposed."""
    note_tools.apply_proposal(db, proposal_id, _user_name(user))


@router.post("/proposals/{proposal_id}/discard", status_code=204)
def discard_proposal(proposal_id: uuid.UUID, db: Session = Depends(get_db), user: AuthUser = Depends(current_user)):
    """Discard an action the agent proposed."""
    note_tools.discard_proposal(db, proposal_id, _user_name(user))


@router.get("/proposals", response_model=list[s.AgentProposalOut])
def list_proposals(status: e.ProposalStatus | None = e.ProposalStatus.PENDING, db: Session = Depends(get_db)):
    """List the actions the agent proposed (pending ones by default), with a readable description."""
    return note_tools.list_proposals(db, status)


@router.get("/notes/{interaction_id}/actions", response_model=list[s.AgentActionOut])
def list_actions(interaction_id: uuid.UUID, db: Session = Depends(get_db)):
    """List what the agent did with a note."""
    return note_tools.list_actions(db, interaction_id)
