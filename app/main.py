"""AgentGuard: the web application entry point.

Run with:  uvicorn app.main:app --reload
"""

import hmac
from datetime import datetime, timezone

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.approvals import APPROVAL_LIFETIME, ApprovalStatus, can_transition
from app.auth import API_KEY_PREFIX, generate_api_key, hash_api_key, parse_bearer_token
from app.config import Settings, get_settings
from app.db import get_session
from app.forwarder import ForwardError, forward_call, get_http_client
from app.models import Agent, Approval, Policy, Tool
from app.policy import Decision, Outcome, PolicyRule, decide
from app.tokens import TOKEN_LIFETIME, create_access_token, read_access_token
from app.schemas import (
    AgentCreate,
    AgentCreated,
    AgentRead,
    ApprovalPending,
    ApprovalRead,
    PolicyRead,
    ToolCallRequest,
    ToolCallResponse,
    ToolCreate,
    ToolRead,
    TokenResponse,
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


def _agent_from_api_key(session: Session, api_key: str) -> Agent | None:
    """Find the agent whose key hash matches, or None.

    We never store or compare plain keys. The comparison happens inside
    Postgres (WHERE key_hash = ...), on hashes.
    """
    return session.scalars(select(Agent).where(Agent.key_hash == hash_api_key(api_key))).first()


def _agent_from_jwt(session: Session, token: str, secret: str) -> Agent | None:
    """Find the agent named inside a valid JWT, or None if the token is bad."""
    agent_name = read_access_token(token, secret)
    if agent_name is None:
        return None
    return session.scalars(select(Agent).where(Agent.name == agent_name)).first()


def _require_active(agent: Agent | None) -> Agent:
    """401 if we do not know the agent, 403 if it is switched off."""
    if agent is None:
        raise _unauthorized()
    if not agent.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "agent not allowed")
    return agent


def get_agent_from_api_key(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
) -> Agent:
    """FastAPI dependency: the calling agent, proven by its API KEY only.

    Used by POST /token. A JWT is NOT accepted here: otherwise a stolen
    token could be swapped for a fresh one forever, and never expire.
    """
    api_key = parse_bearer_token(authorization)
    if api_key is None or not api_key.startswith(API_KEY_PREFIX):
        raise _unauthorized()
    return _require_active(_agent_from_api_key(session, api_key))


def get_current_agent(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Agent:
    """FastAPI dependency: the calling agent, proven by an API key OR a JWT.

    401 = we do not know who you are (no credential, malformed, unknown, expired).
    403 = we know who you are, but you are switched off.
    """
    credential = parse_bearer_token(authorization)
    if credential is None:
        raise _unauthorized()
    # Our API keys always start with "ag_"; anything else is treated as a JWT.
    if credential.startswith(API_KEY_PREFIX):
        agent = _agent_from_api_key(session, credential)
    else:
        agent = _agent_from_jwt(session, credential, settings.jwt_secret)
    # is_active is checked on EVERY call, JWT or not: switching an agent off
    # stops its tokens at once, even if they have not expired yet.
    return _require_active(agent)


def _unauthorized() -> HTTPException:
    """401 reply. The WWW-Authenticate header tells the client which scheme to use."""
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED,
        "missing or invalid credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


@app.post("/token")
def issue_token(
    agent: Agent = Depends(get_agent_from_api_key),
    settings: Settings = Depends(get_settings),
) -> TokenResponse:
    """Swap an API key for a short-lived JWT access token.

    The agent can then send the JWT instead of its key, so the long-lived
    key travels over the network far less often.
    """
    token = create_access_token(agent.name, settings.jwt_secret)
    return TokenResponse(
        access_token=token,
        expires_in=int(TOKEN_LIFETIME.total_seconds()),
    )


@app.post("/tool-calls")
def create_tool_call(
    request: ToolCallRequest,
    response: Response,
    agent: Agent = Depends(get_current_agent),
    session: Session = Depends(get_session),
    http_client: httpx.Client = Depends(get_http_client),
) -> ToolCallResponse | ApprovalPending:
    """Check a tool call, forward it to the real tool, and relay the answer.

    By the time this runs, get_current_agent has proved who is calling.
    The agent's identity comes ONLY from its key, never from the request body.
    Every check runs BEFORE anything is sent to the tool.
    """
    tool = session.scalars(select(Tool).where(Tool.name == request.tool)).first()
    if tool is None or not tool.is_active or not tool.url:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "tool not allowed")

    decision = check_policy(session, agent.name, tool.name, request.arguments)
    if decision.outcome == Outcome.NEEDS_APPROVAL:
        # Do NOT run it. Park it for a human and tell the agent where to look.
        # 202 Accepted = "received, but not done yet".
        approval = _create_approval(session, agent.name, tool.name, request.arguments)
        response.status_code = status.HTTP_202_ACCEPTED
        return ApprovalPending(approval_id=approval.id, expires_at=approval.expires_at)
    if not decision.allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, decision.reason)

    try:
        result = forward_call(http_client, tool.url, request.arguments)
    except ForwardError as error:
        raise HTTPException(error.status_code, error.message)

    return ToolCallResponse(
        status="ok",
        agent_id=agent.name,
        tool=request.tool,
        result=result,
    )


def _load_rules(session: Session, agent_name: str, tool_name: str) -> list[PolicyRule]:
    """Fetch the stored rules for this agent and tool, as engine objects."""
    rows = session.scalars(
        select(Policy).where(Policy.agent_name == agent_name, Policy.tool_name == tool_name)
    ).all()
    # PolicyRule(...) re-validates every stored rule. A row damaged in the
    # database raises here, and check_policy turns that into a deny.
    return [
        PolicyRule(agent=r.agent_name, tool=r.tool_name, effect=r.effect, arguments=r.arguments)
        for r in rows
    ]


def check_policy(session: Session, agent_name: str, tool_name: str, arguments: dict) -> Decision:
    """Load the rules and ask the engine. Any error at all -> deny (fail closed)."""
    try:
        rules = _load_rules(session, agent_name, tool_name)
    except Exception:
        return Decision(Outcome.DENY, "policy check failed")
    return decide(agent_name, tool_name, arguments, rules)


def require_admin(
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
) -> None:
    """FastAPI dependency: let the request through only if it carries the admin key.

    Agents' keys do NOT work here: agents must never register or switch on
    agents and tools themselves.
    """
    sent_key = parse_bearer_token(authorization)
    # compare_digest takes the same time whether the first or the last
    # character differs, so response timing reveals nothing about the key.
    # (Here Python compares two PLAIN secrets, so this matters.)
    if sent_key is None or not hmac.compare_digest(
        sent_key.encode("utf-8"), settings.admin_api_key.encode("utf-8")
    ):
        raise _unauthorized()


# --- Registry endpoints (admin only: dependencies=[Depends(require_admin)]) ---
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


@app.post("/agents", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def register_agent(body: AgentCreate, session: Session = Depends(get_session)) -> AgentCreated:
    """Register a new agent and give it an API key. It starts inactive.

    The plain key is returned in this reply and never again: only its hash
    is saved. If the agent loses it, it needs a new key (not built yet).
    """
    api_key = generate_api_key()
    agent = Agent(name=body.name, key_hash=hash_api_key(api_key))
    _save_or_conflict(session, agent, "agent")
    # Build the reply from the saved row, then add the one-time plain key.
    agent_data = AgentRead.model_validate(agent).model_dump()
    return AgentCreated(**agent_data, api_key=api_key)


@app.get("/agents", dependencies=[Depends(require_admin)])
def list_agents(session: Session = Depends(get_session)) -> list[AgentRead]:
    """List every registered agent, oldest first."""
    agents = session.scalars(select(Agent).order_by(Agent.id)).all()
    return [AgentRead.model_validate(a) for a in agents]


@app.post("/tools", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def register_tool(body: ToolCreate, session: Session = Depends(get_session)) -> ToolRead:
    """Register a new tool. It starts inactive (deny by default)."""
    tool = Tool(name=body.name, description=body.description, url=body.url)
    _save_or_conflict(session, tool, "tool")
    return ToolRead.model_validate(tool)


@app.get("/tools", dependencies=[Depends(require_admin)])
def list_tools(session: Session = Depends(get_session)) -> list[ToolRead]:
    """List every registered tool, oldest first."""
    tools = session.scalars(select(Tool).order_by(Tool.id)).all()
    return [ToolRead.model_validate(t) for t in tools]


# --- Activation: switch a registered agent or tool on (admin only) ---


def _find_by_name(session: Session, model: type[Agent] | type[Tool], name: str, kind: str) -> Agent | Tool:
    """Fetch one row by its unique name, or answer 404 if there is none."""
    row = session.scalars(select(model).where(model.name == name)).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{kind} not found")
    return row


@app.post("/agents/{name}/activate", dependencies=[Depends(require_admin)])
def activate_agent(name: str, session: Session = Depends(get_session)) -> AgentRead:
    """Switch an agent on, so its tool calls are no longer denied for being inactive."""
    agent = _find_by_name(session, Agent, name, "agent")
    agent.is_active = True
    session.commit()
    return AgentRead.model_validate(agent)


@app.post("/tools/{name}/activate", dependencies=[Depends(require_admin)])
def activate_tool(name: str, session: Session = Depends(get_session)) -> ToolRead:
    """Switch a tool on. Refused (409) if the tool has no url to forward to."""
    tool = _find_by_name(session, Tool, name, "tool")
    if not tool.url:
        raise HTTPException(status.HTTP_409_CONFLICT, "tool has no url; cannot activate")
    tool.is_active = True
    session.commit()
    return ToolRead.model_validate(tool)


# --- Policies: which agent may call which tool, with which arguments (admin only) ---


def _policy_read(row: Policy) -> PolicyRead:
    """Turn a stored row into the API reply (column names -> rule field names)."""
    return PolicyRead(
        id=row.id,
        agent=row.agent_name,
        tool=row.tool_name,
        effect=row.effect,
        arguments=row.arguments,
        created_at=row.created_at,
    )


@app.post("/policies", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def create_policy(body: PolicyRule, session: Session = Depends(get_session)) -> PolicyRead:
    """Add one rule. The body was already validated by PolicyRule (bad rule -> 422)."""
    _find_by_name(session, Agent, body.agent, "agent")  # 404 if unknown
    _find_by_name(session, Tool, body.tool, "tool")
    row = Policy(
        agent_name=body.agent,
        tool_name=body.tool,
        effect=body.effect.value,
        # mode="json": plain dicts and strings that fit in a JSONB column.
        # exclude_none: store only the limits the admin actually set.
        arguments={name: rule.model_dump(mode="json", exclude_none=True) for name, rule in body.arguments.items()},
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return _policy_read(row)


@app.get("/policies", dependencies=[Depends(require_admin)])
def list_policies(session: Session = Depends(get_session)) -> list[PolicyRead]:
    """List every rule, oldest first."""
    rows = session.scalars(select(Policy).order_by(Policy.id)).all()
    return [_policy_read(r) for r in rows]


@app.delete("/policies/{policy_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
def delete_policy(policy_id: int, session: Session = Depends(get_session)) -> Response:
    """Remove one rule. Removing the last allow rule blocks the agent again."""
    row = session.get(Policy, policy_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "policy not found")
    session.delete(row)
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)



# --- Approvals (Phase 6): a human decides, then the call runs AT MOST once ---
#
# The one idea that makes "runs only once" true is _move() below:
#     UPDATE approvals SET status = 'approved' WHERE id = 7 AND status = 'pending'
# The check ("is it still pending?") and the change happen in ONE statement.
# Postgres locks the row while it updates it, so if two requests race, the
# second one waits, then finds status is no longer 'pending' and changes
# 0 rows. Exactly one request "wins" and only the winner runs the tool.


def _now() -> datetime:
    """The current time, with a timezone (Postgres stores timestamptz)."""
    return datetime.now(timezone.utc)


def _create_approval(session: Session, agent_name: str, tool_name: str, arguments: dict) -> Approval:
    """Save a new pending approval and return it (with its id filled in)."""
    row = Approval(
        agent_name=agent_name,
        tool_name=tool_name,
        arguments=arguments,
        status=ApprovalStatus.PENDING.value,
        expires_at=_now() + APPROVAL_LIFETIME,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def _move(
    session: Session,
    approval_id: int,
    current: ApprovalStatus,
    new: ApprovalStatus,
    conditions: list[ColumnElement[bool]] | None = None,
    **values: object,
) -> bool:
    """Atomically move one approval from `current` to `new`.

    Returns True only if THIS call made the change. False means someone else
    got there first, or the row was not in `current`, or the move is illegal.
    """
    if not can_transition(current, new):  # your function guards every move
        return False
    statement = (
        update(Approval)
        .where(Approval.id == approval_id, Approval.status == current, *(conditions or []))
        .values(status=new, **values)
    )
    result = session.execute(statement)
    session.commit()
    # rowcount = how many rows the UPDATE changed: 1 = we won, 0 = we did not.
    return result.rowcount == 1


def _expire_overdue(session: Session) -> None:
    """Mark every pending approval whose time is up as expired.

    Called before reading or deciding approvals, so nobody sees (or approves)
    a request that is already too old. "Lazy" expiry: no background job needed.
    """
    session.execute(
        update(Approval)
        .where(Approval.status == ApprovalStatus.PENDING, Approval.expires_at <= _now())
        .values(status=ApprovalStatus.EXPIRED)
    )
    session.commit()


def _not_pending_error(session: Session, approval_id: int) -> HTTPException:
    """Why a decision could not be made: 404 if there is no such approval, else 409."""
    row = session.get(Approval, approval_id)
    if row is None:
        return HTTPException(status.HTTP_404_NOT_FOUND, "approval not found")
    return HTTPException(status.HTTP_409_CONFLICT, f"approval is {row.status}, not pending")


def _tool_if_still_allowed(session: Session, approval: Approval) -> Tool | None:
    """Re-check everything at RUN time, not just at request time.

    Minutes may have passed since the agent asked: the agent or tool may
    have been switched off, or a deny rule added. Returns the tool, or None.
    """
    agent = session.scalars(select(Agent).where(Agent.name == approval.agent_name)).first()
    tool = session.scalars(select(Tool).where(Tool.name == approval.tool_name)).first()
    if agent is None or not agent.is_active:
        return None
    if tool is None or not tool.is_active or not tool.url:
        return None
    decision = check_policy(session, agent.name, tool.name, approval.arguments)
    if decision.outcome == Outcome.DENY:
        return None
    return tool


def _run_approved(session: Session, approval: Approval, http_client: httpx.Client) -> None:
    """Run an approved call once and record executed or failed.

    No retries on failure: we cannot know whether the tool did the work
    before it failed, and running a refund twice is worse than not at all.
    A human looks at "failed" and decides what to do.
    """
    tool = _tool_if_still_allowed(session, approval)
    if tool is None:
        _move(session, approval.id, ApprovalStatus.APPROVED, ApprovalStatus.FAILED, error="call is no longer allowed")
        return
    try:
        result = forward_call(http_client, tool.url, approval.arguments)
    except ForwardError as error:
        _move(session, approval.id, ApprovalStatus.APPROVED, ApprovalStatus.FAILED, error=error.message)
        return
    _move(session, approval.id, ApprovalStatus.APPROVED, ApprovalStatus.EXECUTED, result=result)


@app.get("/approvals", dependencies=[Depends(require_admin)])
def list_approvals(
    # alias="status": the URL says ?status=pending, but "status" is already
    # the name of FastAPI's status-code module in this file.
    status_filter: ApprovalStatus | None = Query(default=None, alias="status"),
    session: Session = Depends(get_session),
) -> list[ApprovalRead]:
    """List approvals, oldest first. ?status=pending shows the ones waiting for a human."""
    _expire_overdue(session)
    query = select(Approval).order_by(Approval.id)
    if status_filter is not None:
        query = query.where(Approval.status == status_filter)
    return [ApprovalRead.model_validate(a) for a in session.scalars(query).all()]


@app.post("/approvals/{approval_id}/approve", dependencies=[Depends(require_admin)])
def approve(
    approval_id: int,
    session: Session = Depends(get_session),
    http_client: httpx.Client = Depends(get_http_client),
) -> ApprovalRead:
    """A human says yes: run the call now, once, and return what happened.

    A second approve (double click, retry, another admin) gets 409 and the
    tool is NOT called again.
    """
    _expire_overdue(session)
    won = _move(
        session,
        approval_id,
        ApprovalStatus.PENDING,
        ApprovalStatus.APPROVED,
        # Also checked inside the UPDATE, so it cannot expire between checks.
        conditions=[Approval.expires_at > _now()],
        decided_at=_now(),
    )
    if not won:
        raise _not_pending_error(session, approval_id)
    approval = session.get(Approval, approval_id)
    _run_approved(session, approval, http_client)
    session.refresh(approval)
    return ApprovalRead.model_validate(approval)


@app.post("/approvals/{approval_id}/reject", dependencies=[Depends(require_admin)])
def reject(approval_id: int, session: Session = Depends(get_session)) -> ApprovalRead:
    """A human says no. The call never runs."""
    _expire_overdue(session)
    won = _move(
        session,
        approval_id,
        ApprovalStatus.PENDING,
        ApprovalStatus.REJECTED,
        conditions=[Approval.expires_at > _now()],
        decided_at=_now(),
    )
    if not won:
        raise _not_pending_error(session, approval_id)
    return ApprovalRead.model_validate(session.get(Approval, approval_id))


@app.get("/approvals/{approval_id}")
def read_own_approval(
    approval_id: int,
    agent: Agent = Depends(get_current_agent),
    session: Session = Depends(get_session),
) -> ApprovalRead:
    """An agent checks on ITS OWN request (pending, executed + result, ...).

    Another agent's approval answers 404, not 403: a 403 would confirm that
    approval number N exists, which is already a small leak.
    """
    _expire_overdue(session)
    row = session.get(Approval, approval_id)
    if row is None or row.agent_name != agent.name:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "approval not found")
    return ApprovalRead.model_validate(row)
