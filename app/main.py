"""AgentGuard: the web application entry point.

Run with:  uvicorn app.main:app --reload
"""

import hmac
import logging
import time
from datetime import datetime, timezone

import httpx
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse
from redis import Redis
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.approvals import APPROVAL_LIFETIME, ApprovalStatus, can_transition
from app.audit import AuditError, Auditor, verify_report
from app.auth import API_KEY_PREFIX, generate_api_key, hash_api_key, parse_bearer_token
from app.config import Settings, get_settings
from app.db import get_session
from app.forwarder import ForwardError, forward_call, get_http_client
from app.injection import scan_arguments, scan_output
from app.mcp_forwarder import Connector, forward_mcp_call, get_mcp_connector
from app.limits import (
    MINUTE,
    LimitUnavailable,
    count_failed_auth,
    hit_rate_limit,
    is_locked_out,
    redis_client,
    seconds_left,
    spend_daily_budget,
)
from app.masking import mask_data
from app.models import Agent, Approval, AuditLog, Policy, Tool
from app.policy import Decision, Outcome, PolicyRule, decide
from app.tokens import TOKEN_LIFETIME, create_access_token, read_access_token
from app.schemas import (
    AgentCreate,
    AgentCreated,
    AgentRead,
    ApprovalPending,
    ApprovalRead,
    AuditRead,
    AuditVerifyResult,
    PolicyRead,
    ToolCallRequest,
    ToolCallResponse,
    ToolCreate,
    ToolRead,
    TokenResponse,
)

# The application object. uvicorn looks for this variable by name ("app").
app = FastAPI(title="AgentGuard")

logger = logging.getLogger("agentguard")

# Who did it, as written in the audit log.
ADMIN_ACTOR = "admin"      # one shared admin key: we cannot tell admins apart yet
SYSTEM_ACTOR = "system"    # AgentGuard itself (expiry, running an approved call)
UNKNOWN_ACTOR = "unknown"  # a caller we could not identify


def _agent_actor(name: str) -> str:
    return f"agent:{name}"


@app.exception_handler(AuditError)
def audit_unavailable(request: Request, exc: AuditError) -> JSONResponse:
    """If the audit log cannot be written, the action does not happen (fail closed).

    An action with no record is exactly what an attacker wants, so "could not
    log it" is treated like "not allowed". 503 = temporarily unavailable.
    """
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "audit log unavailable; action blocked"},
    )


@app.exception_handler(LimitUnavailable)
def limiter_unavailable(request: Request, exc: LimitUnavailable) -> JSONResponse:
    """If Redis is down we cannot count, so we cannot enforce limits: block (fail closed).

    The other choice, "fail open" (let everything through while Redis is
    down), keeps the service up, but an attacker who can knock Redis over
    would then switch off every limit.
    """
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "rate limiter unavailable; request blocked"},
    )


def get_redis(settings: Settings = Depends(get_settings)) -> Redis:
    """FastAPI dependency: the shared Redis client (tests swap in a test database)."""
    return redis_client(settings.redis_url)


def _too_many_requests(detail: str, retry_after: int) -> HTTPException:
    """429 reply. Retry-After tells a well-behaved client how many seconds to wait."""
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS, detail, headers={"Retry-After": str(retry_after)}
    )


@app.get("/")
def read_root() -> dict[str, str]:
    """Answer GET / with a greeting, to prove the server is running."""
    return {"message": "Hello from AgentGuard"}
@app.get("/health")
def read_health() -> dict[str,str]:
    """."""
    return {"status":"ok"}


def get_auditor(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> Auditor:
    """FastAPI dependency: the audit log for this request.

    FastAPI gives every dependency in one request the SAME session, so the
    auditor writes inside the endpoint's own transaction.
    """
    return Auditor(session, settings.audit_key)


# --- Authentication (Phase 4), now with failed attempts logged ---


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


def _client_ip(request: Request) -> str:
    """The caller's IP address. Behind a proxy this is the PROXY's address
    (then every caller shares one counter); see docs/phase-8.md."""
    return request.client.host if request.client else "unknown"


def _refuse_if_locked_out(request: Request, r: Redis, settings: Settings) -> None:
    """Phase 8: an IP that failed too often this minute is refused AT ONCE.

    No database lookup and no audit write, so a flood of bad keys can no
    longer queue up on the audit lock and slow everyone down. Even a correct
    key is refused while locked out: otherwise guessing would still pay off.
    """
    now = time.time()
    if is_locked_out(r, _client_ip(request), settings.failed_auth_per_minute, now):
        raise _too_many_requests("too many failed attempts; try again later", seconds_left(now, MINUTE))


def _record_failed_auth(request: Request, r: Redis, settings: Settings, auditor: Auditor, reason: str) -> None:
    """Count one failed login for this IP and log it.

    At most `failed_auth_per_minute` entries per IP per minute reach the audit
    log; the last one says locked_out=true. After that _refuse_if_locked_out
    stops the requests before they get here.
    """
    result = count_failed_auth(r, _client_ip(request), settings.failed_auth_per_minute, time.time())
    if result.count > result.limit:
        return  # a few slipped past the lock-out check at the same moment: already logged enough
    details: dict = {"reason": reason}
    if result.count == result.limit:
        details["locked_out"] = True
    auditor.record(UNKNOWN_ACTOR, "auth.failed", request.url.path, "failed", details)


def _require_active(agent: Agent | None, auditor: Auditor, request: Request, r: Redis, settings: Settings) -> Agent:
    """401 if we do not know the agent, 403 if it is switched off. Both are logged.

    The credential itself is NEVER logged, not even part of it.
    """
    if agent is None:
        _record_failed_auth(request, r, settings, auditor, "missing or invalid credentials")
        raise _unauthorized()
    if not agent.is_active:
        # Not a guessing attempt (the key was right), so not counted for lock-out.
        auditor.record(_agent_actor(agent.name), "auth.failed", request.url.path, "denied", {"reason": "agent inactive"})
        raise HTTPException(status.HTTP_403_FORBIDDEN, "agent not allowed")
    return agent


def get_agent_from_api_key(
    request: Request,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    auditor: Auditor = Depends(get_auditor),
    r: Redis = Depends(get_redis),
) -> Agent:
    """FastAPI dependency: the calling agent, proven by its API KEY only.

    Used by POST /token. A JWT is NOT accepted here: otherwise a stolen
    token could be swapped for a fresh one forever, and never expire.
    """
    _refuse_if_locked_out(request, r, settings)
    api_key = parse_bearer_token(authorization)
    agent = None
    if api_key is not None and api_key.startswith(API_KEY_PREFIX):
        agent = _agent_from_api_key(session, api_key)
    return _require_active(agent, auditor, request, r, settings)


def get_current_agent(
    request: Request,
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    auditor: Auditor = Depends(get_auditor),
    r: Redis = Depends(get_redis),
) -> Agent:
    """FastAPI dependency: the calling agent, proven by an API key OR a JWT.

    401 = we do not know who you are (no credential, malformed, unknown, expired).
    403 = we know who you are, but you are switched off.
    429 = this IP failed too many times this minute (Phase 8).
    """
    _refuse_if_locked_out(request, r, settings)
    credential = parse_bearer_token(authorization)
    agent = None
    # Our API keys always start with "ag_"; anything else is treated as a JWT.
    if credential is not None and credential.startswith(API_KEY_PREFIX):
        agent = _agent_from_api_key(session, credential)
    elif credential is not None:
        agent = _agent_from_jwt(session, credential, settings.jwt_secret)
    # is_active is checked on EVERY call, JWT or not: switching an agent off
    # stops its tokens at once, even if they have not expired yet.
    return _require_active(agent, auditor, request, r, settings)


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
    auditor: Auditor = Depends(get_auditor),
) -> TokenResponse:
    """Swap an API key for a short-lived JWT access token.

    The agent can then send the JWT instead of its key, so the long-lived
    key travels over the network far less often.
    """
    token = create_access_token(agent.name, settings.jwt_secret)
    lifetime = int(TOKEN_LIFETIME.total_seconds())
    # Logged BEFORE the token is handed out: no log entry, no token.
    auditor.record(_agent_actor(agent.name), "token.issued", agent.name, "ok", {"expires_in": lifetime})
    return TokenResponse(access_token=token, expires_in=lifetime)


# --- Tool calls ---


@app.post("/tool-calls")
def create_tool_call(
    request: ToolCallRequest,
    response: Response,
    agent: Agent = Depends(get_current_agent),
    session: Session = Depends(get_session),
    http_client: httpx.Client = Depends(get_http_client),
    mcp_connector: Connector = Depends(get_mcp_connector),
    auditor: Auditor = Depends(get_auditor),
    r: Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> ToolCallResponse | ApprovalPending:
    """Check a tool call, forward it to the real tool, and relay the answer.

    By the time this runs, get_current_agent has proved who is calling.
    The agent's identity comes ONLY from its key, never from the request body.
    Every check runs BEFORE anything is sent to the tool, cheapest first:

        rate limit -> tool known? -> injection scan -> policy -> daily budget
        -> forward (HTTP or MCP, by tool.kind) -> scan reply for prompt injection -> mask -> answer

    Audit: argument NAMES are logged, never their values (they may be personal data).
    """
    actor = _agent_actor(agent.name)
    argument_names = {"arguments": sorted(request.arguments)}

    # Phase 8: per-agent rate limit. Only the FIRST refusal in a minute is
    # logged, so a flood cannot flood the audit log too.
    rate = hit_rate_limit(r, agent.name, settings.rate_limit_per_minute, time.time())
    if not rate.allowed:
        if rate.first_refusal:
            auditor.record(actor, "tool_call.throttled", request.tool, "denied",
                           {"reason": "rate limit", "limit_per_minute": rate.limit})
        raise _too_many_requests("rate limit exceeded", rate.retry_after)

    tool = session.scalars(select(Tool).where(Tool.name == request.tool)).first()
    if tool is None or not tool.is_active or not tool.url:
        auditor.record(actor, "tool_call.denied", request.tool, "denied", {**argument_names, "reason": "tool not allowed"})
        raise HTTPException(status.HTTP_403_FORBIDDEN, "tool not allowed")

    # Phase 9: arguments that look like path traversal, SQL or shell injection.
    # Runs before the policy, so it also guards calls that would be parked for approval.
    suspicious = scan_arguments(request.arguments)
    if suspicious is not None:
        auditor.record(actor, "tool_call.denied", tool.name, "denied", {**argument_names, "reason": suspicious})
        raise HTTPException(status.HTTP_403_FORBIDDEN, suspicious)

    decision = check_policy(session, agent.name, tool.name, request.arguments)
    if decision.outcome == Outcome.NEEDS_APPROVAL:
        # Do NOT run it. Park it for a human and tell the agent where to look.
        # The approval row and its audit entry are saved together (one commit).
        approval = _create_approval(session, agent.name, tool.name, request.arguments)
        auditor.add(actor, "tool_call.parked", tool.name, "pending", {**argument_names, "approval_id": approval.id})
        session.commit()
        # 202 Accepted = "received, but not done yet".
        response.status_code = status.HTTP_202_ACCEPTED
        return ApprovalPending(approval_id=approval.id, expires_at=approval.expires_at)
    if not decision.allowed:
        auditor.record(actor, "tool_call.denied", tool.name, "denied", {**argument_names, "reason": decision.reason})
        raise HTTPException(status.HTTP_403_FORBIDDEN, decision.reason)

    # Phase 8: daily budget. Spent only now, when the call is really going to
    # the tool: denied calls do not use up an agent's budget.
    budget = spend_daily_budget(r, agent.name, settings.daily_call_budget, time.time())
    if not budget.allowed:
        if budget.first_refusal:
            auditor.record(actor, "tool_call.throttled", tool.name, "denied",
                           {"reason": "daily budget", "budget_per_day": budget.limit})
        raise _too_many_requests("daily call budget used up", budget.retry_after)

    # INTENT first, committed BEFORE the tool is called. The tool is outside
    # our database, so its effect cannot be rolled back. If we crash during the
    # call, this entry (with no "completed" after it) is the evidence.
    # If it cannot be written, AuditError -> 503 and the tool is never called.
    intent = auditor.record(actor, "tool_call.forwarding", tool.name, "intent", argument_names)
    intent_id = intent.id

    try:
        result = call_tool(tool, request.arguments, http_client, mcp_connector)
    except ForwardError as error:
        _record_tool_result(auditor, actor, tool.name, intent_id, "error", error.status_code)
        raise HTTPException(error.status_code, error.message)

    # Phase 9: a reply that tries to give the agent orders is withheld.
    # The tool DID run (that cannot be undone); only its reply is not passed on.
    flagged = scan_output(result)
    if flagged is not None:
        _record_tool_result(auditor, actor, tool.name, intent_id, "blocked", status.HTTP_200_OK, {"reason": flagged})
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"tool reply withheld: {flagged}")

    # Phase 9: hide emails, card numbers, ... before the agent sees them.
    masked_result, masked = mask_data(result)
    _record_tool_result(auditor, actor, tool.name, intent_id, "ok", status.HTTP_200_OK,
                        {"masked": masked} if masked else None)
    return ToolCallResponse(
        status="ok",
        agent_id=agent.name,
        tool=request.tool,
        result=masked_result,
        masked=masked,
    )


def call_tool(tool: Tool, arguments: dict, http_client: httpx.Client, mcp_connector: Connector) -> object:
    """Send the call to the tool the way its kind says. Raises ForwardError.

    The ONLY place that knows tools come in kinds: every check before and
    after this (policy, approval, scans, masking, audit) is the same for both.
    """
    if tool.kind == "mcp":
        return forward_mcp_call(mcp_connector(tool.url), tool.name, arguments)
    if tool.kind == "http":
        return forward_call(http_client, tool.url, arguments)
    # Unknown kind (the CHECK constraint should make this impossible): fail closed.
    raise ForwardError(502, "tool has an unknown kind")


def _record_tool_result(auditor: Auditor, actor: str, tool: str, intent_id: int, outcome: str,
                        status_code: int, extra: dict | None = None) -> None:
    """Log how a forwarded call ended, linked to its intent entry.

    The tool has ALREADY acted, so failing the request now would not undo
    anything and might make the agent retry (a second refund). If this write
    fails we still answer the agent; the intent with no result shows the gap.
    """
    details = {"intent_id": intent_id, "status_code": status_code, **(extra or {})}
    try:
        auditor.record(actor, "tool_call.completed", tool, outcome, details)
    except AuditError:
        logger.error("audit write failed after a tool call; intent %s has no result entry", intent_id)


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
    request: Request,
    authorization: str | None = Header(default=None),
    settings: Settings = Depends(get_settings),
    auditor: Auditor = Depends(get_auditor),
    r: Redis = Depends(get_redis),
) -> None:
    """FastAPI dependency: let the request through only if it carries the admin key.

    Agents' keys do NOT work here: agents must never register or switch on
    agents and tools themselves. Failed attempts are logged and counted
    toward the same per-IP lock-out as agent logins.
    """
    _refuse_if_locked_out(request, r, settings)
    sent_key = parse_bearer_token(authorization)
    # compare_digest takes the same time whether the first or the last
    # character differs, so response timing reveals nothing about the key.
    # (Here Python compares two PLAIN secrets, so this matters.)
    if sent_key is None or not hmac.compare_digest(
        sent_key.encode("utf-8"), settings.admin_api_key.encode("utf-8")
    ):
        _record_failed_auth(request, r, settings, auditor, "admin key required")
        raise _unauthorized()


# --- Registry endpoints (admin only: dependencies=[Depends(require_admin)]) ---
# These are plain "def", not "async def": our SQLAlchemy session is synchronous
# (it blocks while waiting for Postgres). FastAPI runs plain "def" endpoints in a
# separate thread, so a slow query does not freeze every other request.
#
# Audit pattern for admin actions (changes INSIDE our own database):
#   success -> the change and its "succeeded" entry are committed TOGETHER,
#              so the log can never claim a change that did not happen.
#   failure -> rollback, then a "failed" entry with the reason.


def _commit_with_audit(session: Session, auditor: Auditor, action: str, target: str,
                       details: dict | None = None) -> None:
    """Save the change and its audit entry in ONE commit: both or neither."""
    auditor.add(ADMIN_ACTOR, action, target, "succeeded", details)
    session.commit()


def _fail(auditor: Auditor, action: str, target: str, code: int, reason: str) -> HTTPException:
    """Log a failed admin action (nothing changed) and build the HTTP error."""
    auditor.session.rollback()
    auditor.record(ADMIN_ACTOR, action, target, "failed", {"reason": reason})
    return HTTPException(code, reason)


def _insert_or_conflict(session: Session, auditor: Auditor, row: Agent | Tool, kind: str) -> None:
    """Insert a row (not yet committed); a duplicate name -> logged, HTTP 409."""
    name = row.name  # read now: after a rollback the row object is no longer usable
    session.add(row)
    try:
        # flush = send the INSERT now, inside the transaction, so the UNIQUE
        # constraint fires here, before anything is committed or logged.
        session.flush()
    except IntegrityError:
        raise _fail(auditor, f"{kind}.register", name, status.HTTP_409_CONFLICT, f"{kind} name already registered")


@app.post("/agents", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def register_agent(
    body: AgentCreate,
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> AgentCreated:
    """Register a new agent and give it an API key. It starts inactive.

    The plain key is returned in this reply and never again: only its hash
    is saved. If the agent loses it, it needs a new key (not built yet).
    The key is NOT in the audit log, not even its hash.
    """
    api_key = generate_api_key()
    agent = Agent(name=body.name, key_hash=hash_api_key(api_key))
    _insert_or_conflict(session, auditor, agent, "agent")
    _commit_with_audit(session, auditor, "agent.register", body.name)
    session.refresh(agent)  # reload id, created_at that Postgres filled in
    # Build the reply from the saved row, then add the one-time plain key.
    agent_data = AgentRead.model_validate(agent).model_dump()
    return AgentCreated(**agent_data, api_key=api_key)


@app.get("/agents", dependencies=[Depends(require_admin)])
def list_agents(session: Session = Depends(get_session)) -> list[AgentRead]:
    """List every registered agent, oldest first."""
    agents = session.scalars(select(Agent).order_by(Agent.id)).all()
    return [AgentRead.model_validate(a) for a in agents]


@app.post("/tools", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def register_tool(
    body: ToolCreate,
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> ToolRead:
    """Register a new tool. It starts inactive (deny by default)."""
    tool = Tool(name=body.name, description=body.description, url=body.url, kind=body.kind)
    _insert_or_conflict(session, auditor, tool, "tool")
    _commit_with_audit(session, auditor, "tool.register", body.name, {"url": body.url, "kind": body.kind})
    session.refresh(tool)
    return ToolRead.model_validate(tool)


@app.get("/tools", dependencies=[Depends(require_admin)])
def list_tools(session: Session = Depends(get_session)) -> list[ToolRead]:
    """List every registered tool, oldest first."""
    tools = session.scalars(select(Tool).order_by(Tool.id)).all()
    return [ToolRead.model_validate(t) for t in tools]


# --- Activation: switch a registered agent or tool on (admin only) ---


def _find_by_name(session: Session, auditor: Auditor, model: type[Agent] | type[Tool],
                  name: str, kind: str, action: str, target: str) -> Agent | Tool:
    """Fetch one row by its unique name, or log the failed action and answer 404."""
    row = session.scalars(select(model).where(model.name == name)).first()
    if row is None:
        raise _fail(auditor, action, target, status.HTTP_404_NOT_FOUND, f"{kind} not found")
    return row


@app.post("/agents/{name}/activate", dependencies=[Depends(require_admin)])
def activate_agent(
    name: str,
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> AgentRead:
    """Switch an agent on, so its tool calls are no longer denied for being inactive."""
    agent = _find_by_name(session, auditor, Agent, name, "agent", "agent.activate", name)
    agent.is_active = True
    _commit_with_audit(session, auditor, "agent.activate", name)
    return AgentRead.model_validate(agent)


@app.post("/tools/{name}/activate", dependencies=[Depends(require_admin)])
def activate_tool(
    name: str,
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> ToolRead:
    """Switch a tool on. Refused (409) if the tool has no url to forward to."""
    tool = _find_by_name(session, auditor, Tool, name, "tool", "tool.activate", name)
    if not tool.url:
        raise _fail(auditor, "tool.activate", name, status.HTTP_409_CONFLICT, "tool has no url; cannot activate")
    tool.is_active = True
    _commit_with_audit(session, auditor, "tool.activate", name)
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


def _policy_details(row: Policy) -> dict:
    """What a rule says, for the audit log (rules are settings, not personal data)."""
    return {"agent": row.agent_name, "tool": row.tool_name, "effect": row.effect, "arguments": row.arguments}


@app.post("/policies", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
def create_policy(
    body: PolicyRule,
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> PolicyRead:
    """Add one rule. The body was already validated by PolicyRule (bad rule -> 422)."""
    target = f"{body.agent}->{body.tool}"
    _find_by_name(session, auditor, Agent, body.agent, "agent", "policy.create", target)  # 404 if unknown
    _find_by_name(session, auditor, Tool, body.tool, "tool", "policy.create", target)
    row = Policy(
        agent_name=body.agent,
        tool_name=body.tool,
        effect=body.effect.value,
        # mode="json": plain dicts and strings that fit in a JSONB column.
        # exclude_none: store only the limits the admin actually set.
        arguments={name: rule.model_dump(mode="json", exclude_none=True) for name, rule in body.arguments.items()},
    )
    session.add(row)
    session.flush()  # get row.id for the audit entry, still uncommitted
    _commit_with_audit(session, auditor, "policy.create", f"policy:{row.id}", _policy_details(row))
    session.refresh(row)
    return _policy_read(row)


@app.get("/policies", dependencies=[Depends(require_admin)])
def list_policies(session: Session = Depends(get_session)) -> list[PolicyRead]:
    """List every rule, oldest first."""
    rows = session.scalars(select(Policy).order_by(Policy.id)).all()
    return [_policy_read(r) for r in rows]


@app.delete("/policies/{policy_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
def delete_policy(
    policy_id: int,
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> Response:
    """Remove one rule. Removing the last allow rule blocks the agent again."""
    target = f"policy:{policy_id}"
    row = session.get(Policy, policy_id)
    if row is None:
        raise _fail(auditor, "policy.delete", target, status.HTTP_404_NOT_FOUND, "policy not found")
    details = _policy_details(row)  # what the deleted rule said, kept in the log
    session.delete(row)
    session.flush()
    _commit_with_audit(session, auditor, "policy.delete", target, details)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Approvals (Phase 6): a human decides, then the call runs AT MOST once ---
#
# The one idea that makes "runs only once" true is _move() below:
#     UPDATE approvals SET status = 'approved' WHERE id = 7 AND status = 'pending'
# The check ("is it still pending?") and the change happen in ONE statement.
# Postgres locks the row while it updates it, so if two requests race, the
# second one waits, then finds status is no longer 'pending' and changes
# 0 rows. Exactly one request "wins" and only the winner runs the tool.
#
# Phase 7: _move() no longer commits. The caller adds the audit entry and
# commits both together, so a status change never exists without its entry.


def _now() -> datetime:
    """The current time, with a timezone (Postgres stores timestamptz)."""
    return datetime.now(timezone.utc)


def _create_approval(session: Session, agent_name: str, tool_name: str, arguments: dict) -> Approval:
    """Add a new pending approval (NOT committed) and return it with its id."""
    row = Approval(
        agent_name=agent_name,
        tool_name=tool_name,
        arguments=arguments,
        status=ApprovalStatus.PENDING.value,
        expires_at=_now() + APPROVAL_LIFETIME,
    )
    session.add(row)
    session.flush()  # fills in row.id, still inside the transaction
    return row


def _move(
    session: Session,
    approval_id: int,
    current: ApprovalStatus,
    new: ApprovalStatus,
    conditions: list[ColumnElement[bool]] | None = None,
    **values: object,
) -> bool:
    """Atomically move one approval from `current` to `new`. Does NOT commit.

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
    # rowcount = how many rows the UPDATE changed: 1 = we won, 0 = we did not.
    return result.rowcount == 1


def _expire_overdue(session: Session, auditor: Auditor) -> None:
    """Mark every pending approval whose time is up as expired, and log each one.

    Called before reading or deciding approvals, so nobody sees (or approves)
    a request that is already too old. "Lazy" expiry: no background job needed.
    """
    expired_ids = session.execute(
        update(Approval)
        .where(Approval.status == ApprovalStatus.PENDING, Approval.expires_at <= _now())
        .values(status=ApprovalStatus.EXPIRED)
        .returning(Approval.id)
    ).scalars().all()
    for approval_id in expired_ids:
        auditor.add(SYSTEM_ACTOR, "approval.expired", f"approval:{approval_id}", "expired")
    session.commit()


def _not_pending_error(session: Session, approval_id: int) -> HTTPException:
    """Why a decision could not be made: 404 if there is no such approval, else 409."""
    row = session.get(Approval, approval_id)
    if row is None:
        return HTTPException(status.HTTP_404_NOT_FOUND, "approval not found")
    return HTTPException(status.HTTP_409_CONFLICT, f"approval is {row.status}, not pending")


def _decide(session: Session, auditor: Auditor, approval_id: int, new: ApprovalStatus, action: str) -> Approval:
    """pending -> approved/rejected by a human, logged in the same commit.

    A lost race, an unknown id or an expired request is logged as failed.
    """
    target = f"approval:{approval_id}"
    won = _move(
        session,
        approval_id,
        ApprovalStatus.PENDING,
        new,
        # Also checked inside the UPDATE, so it cannot expire between checks.
        conditions=[Approval.expires_at > _now()],
        decided_at=_now(),
    )
    if not won:
        session.rollback()
        error = _not_pending_error(session, approval_id)
        raise _fail(auditor, action, target, error.status_code, error.detail)
    approval = session.get(Approval, approval_id)
    _commit_with_audit(session, auditor, action, target, {"agent": approval.agent_name, "tool": approval.tool_name})
    return approval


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


def _finish(session: Session, auditor: Auditor, approval_id: int, new: ApprovalStatus,
            outcome: str, details: dict, **values: object) -> None:
    """approved -> executed/failed, logged in the same commit.

    If the audit write fails, the status change rolls back too and the row
    stays "approved": honestly "we do not know how this ended".
    """
    if _move(session, approval_id, ApprovalStatus.APPROVED, new, **values):
        auditor.add(SYSTEM_ACTOR, f"approval.{new.value}", f"approval:{approval_id}", outcome, details)
    session.commit()


def _budget_problem(r: Redis, settings: Settings, agent_name: str) -> str | None:
    """Spend one unit of the agent's daily budget. None if fine, else why not.

    Here a Redis outage becomes a "failed" approval instead of a 503: the
    approval is already marked approved, and a 503 would leave it stuck there.
    """
    try:
        budget = spend_daily_budget(r, agent_name, settings.daily_call_budget, time.time())
    except LimitUnavailable:
        return "rate limiter unavailable"
    return None if budget.allowed else "daily call budget used up"


def _run_approved(session: Session, auditor: Auditor, approval: Approval, http_client: httpx.Client,
                  mcp_connector: Connector, r: Redis, settings: Settings) -> None:
    """Run an approved call once and record executed or failed.

    No retries on failure: we cannot know whether the tool did the work
    before it failed, and running a refund twice is worse than not at all.
    A human looks at "failed" and decides what to do.
    """
    tool = _tool_if_still_allowed(session, approval)
    reason = "call is no longer allowed" if tool is None else _budget_problem(r, settings, approval.agent_name)
    if reason is not None:
        _finish(session, auditor, approval.id, ApprovalStatus.FAILED, "failed", {"reason": reason}, error=reason)
        return
    try:
        result = call_tool(tool, approval.arguments, http_client, mcp_connector)
    except ForwardError as error:
        _finish(session, auditor, approval.id, ApprovalStatus.FAILED, "error",
                {"status_code": error.status_code}, error=error.message)
        return
    # Phase 9: same reply checks as a direct call. The tool ran, so the status
    # is "executed" either way; a suspicious reply is just not stored or shown.
    flagged = scan_output(result)
    if flagged is not None:
        _finish(session, auditor, approval.id, ApprovalStatus.EXECUTED, "blocked",
                {"status_code": 200, "reason": flagged}, error=f"tool reply withheld: {flagged}")
        return
    masked_result, masked = mask_data(result)
    details: dict = {"status_code": 200}
    if masked:
        details["masked"] = masked
    _finish(session, auditor, approval.id, ApprovalStatus.EXECUTED, "ok", details, result=masked_result)


@app.get("/approvals", dependencies=[Depends(require_admin)])
def list_approvals(
    # alias="status": the URL says ?status=pending, but "status" is already
    # the name of FastAPI's status-code module in this file.
    status_filter: ApprovalStatus | None = Query(default=None, alias="status"),
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> list[ApprovalRead]:
    """List approvals, oldest first. ?status=pending shows the ones waiting for a human."""
    _expire_overdue(session, auditor)
    query = select(Approval).order_by(Approval.id)
    if status_filter is not None:
        query = query.where(Approval.status == status_filter)
    return [ApprovalRead.model_validate(a) for a in session.scalars(query).all()]


@app.post("/approvals/{approval_id}/approve", dependencies=[Depends(require_admin)])
def approve(
    approval_id: int,
    session: Session = Depends(get_session),
    http_client: httpx.Client = Depends(get_http_client),
    mcp_connector: Connector = Depends(get_mcp_connector),
    auditor: Auditor = Depends(get_auditor),
    r: Redis = Depends(get_redis),
    settings: Settings = Depends(get_settings),
) -> ApprovalRead:
    """A human says yes: run the call now, once, and return what happened.

    A second approve (double click, retry, another admin) gets 409 and the
    tool is NOT called again.
    """
    _expire_overdue(session, auditor)
    approval = _decide(session, auditor, approval_id, ApprovalStatus.APPROVED, "approval.approve")
    _run_approved(session, auditor, approval, http_client, mcp_connector, r, settings)
    session.refresh(approval)
    return ApprovalRead.model_validate(approval)


@app.post("/approvals/{approval_id}/reject", dependencies=[Depends(require_admin)])
def reject(
    approval_id: int,
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> ApprovalRead:
    """A human says no. The call never runs."""
    _expire_overdue(session, auditor)
    approval = _decide(session, auditor, approval_id, ApprovalStatus.REJECTED, "approval.reject")
    return ApprovalRead.model_validate(approval)


@app.get("/approvals/{approval_id}")
def read_own_approval(
    approval_id: int,
    agent: Agent = Depends(get_current_agent),
    session: Session = Depends(get_session),
    auditor: Auditor = Depends(get_auditor),
) -> ApprovalRead:
    """An agent checks on ITS OWN request (pending, executed + result, ...).

    Another agent's approval answers 404, not 403: a 403 would confirm that
    approval number N exists, which is already a small leak.
    """
    _expire_overdue(session, auditor)
    row = session.get(Approval, approval_id)
    if row is None or row.agent_name != agent.name:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "approval not found")
    return ApprovalRead.model_validate(row)


# --- Audit log (Phase 7): read it, and check nobody changed it (admin only) ---


@app.get("/audit", dependencies=[Depends(require_admin)])
def read_audit_log(
    limit: int = Query(default=100, ge=1, le=1000),
    after_id: int | None = Query(default=None, ge=0),
    session: Session = Depends(get_session),
) -> list[AuditRead]:
    """The newest `limit` entries, shown oldest first.

    after_id (live feed): only entries NEWER than that id, the oldest of them
    first. The dashboard polls with the last id it has, so each poll carries
    just the new entries instead of the same hundreds again.
    """
    if after_id is not None:
        query = select(AuditLog).where(AuditLog.id > after_id).order_by(AuditLog.id).limit(limit)
        return [AuditRead.model_validate(r) for r in session.scalars(query).all()]
    rows = session.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)).all()
    return [AuditRead.model_validate(r) for r in reversed(rows)]


@app.get("/audit/verify", dependencies=[Depends(require_admin)])
def verify_audit_log(
    known_hash: str | None = Query(default=None, min_length=64, max_length=64),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AuditVerifyResult:
    """Recompute the whole chain. intact=false names the first bad entry.

    Not logged itself: then last_hash would change every time you check,
    and saving it to compare later would be pointless.
    """
    return AuditVerifyResult(**verify_report(session, settings.audit_key, known_hash))
