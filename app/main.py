"""AgentGuard: the web application entry point.

Run with:  uvicorn app.main:app --reload
"""

from fastapi import FastAPI

from app.schemas import ToolCallRequest, ToolCallResponse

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
