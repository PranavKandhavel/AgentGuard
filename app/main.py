"""AgentGuard: the web application entry point.

Run with:  uvicorn app.main:app --reload
"""

from fastapi import Depends, FastAPI, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Agent, Tool
from app.schemas import (
    AgentCreate,
    AgentRead,
    ToolCallRequest,
    ToolCallResponse,
    ToolCreate,
    ToolRead,
)

# The application object. uvicorn looks for this variable by name ("app").
app = FastAPI(title="AgentGuard")


@app.get("/")
def read_root() -> dict[str, str]:
    """Answer GET / with a greeting, to prove the server is running."""
    return {"message": "Hello from AgentGuard"}
@app.get("/health")
def read_health() -> dict[str,str]:
    """."""
    return {"status":"ok"}


@app.post("/tool-calls")
async def create_tool_call(request: ToolCallRequest) -> ToolCallResponse:
    """Receive a tool call from an agent.

    By the time this runs, Pydantic has already checked the body.
    Phase 1 only acknowledges the call; later phases will check
    the agent, apply policy, and forward it to the real tool.
    """
    return ToolCallResponse(
        status="received",
        agent_id=request.agent_id,
        tool=request.tool,
    )


# --- Registry endpoints ---
# These are plain "def", not "async def": our SQLAlchemy session is synchronous
# (it blocks while waiting for Postgres). FastAPI runs plain "def" endpoints in a
# separate thread, so a slow query does not freeze every other request.


def _save_or_conflict(session: Session, row: Agent | Tool, kind: str) -> None:
    """Insert a row; turn a duplicate-name error from Postgres into HTTP 409."""
    session.add(row)
    try:
        session.commit()
    except IntegrityError:
        # The UNIQUE constraint fired. Undo the failed transaction, then report it.
        session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, f"{kind} name already registered")
    session.refresh(row)  # reload id, created_at that Postgres filled in


@app.post("/agents", status_code=status.HTTP_201_CREATED)
def register_agent(body: AgentCreate, session: Session = Depends(get_session)) -> AgentRead:
    """Register a new agent. It starts inactive (deny by default)."""
    agent = Agent(name=body.name)
    _save_or_conflict(session, agent, "agent")
    return AgentRead.model_validate(agent)


@app.get("/agents")
def list_agents(session: Session = Depends(get_session)) -> list[AgentRead]:
    """List every registered agent, oldest first."""
    agents = session.scalars(select(Agent).order_by(Agent.id)).all()
    return [AgentRead.model_validate(a) for a in agents]


@app.post("/tools", status_code=status.HTTP_201_CREATED)
def register_tool(body: ToolCreate, session: Session = Depends(get_session)) -> ToolRead:
    """Register a new tool. It starts inactive (deny by default)."""
    tool = Tool(name=body.name, description=body.description)
    _save_or_conflict(session, tool, "tool")
    return ToolRead.model_validate(tool)


@app.get("/tools")
def list_tools(session: Session = Depends(get_session)) -> list[ToolRead]:
    """List every registered tool, oldest first."""
    tools = session.scalars(select(Tool).order_by(Tool.id)).all()
    return [ToolRead.model_validate(t) for t in tools]
