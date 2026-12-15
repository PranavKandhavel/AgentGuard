// Talking to the AgentGuard API. The ONLY file that knows URLs and HTTP.
// Components call these functions and never use fetch() themselves.

// The shape of one approval, as returned by the API (ApprovalRead in app/schemas.py).
// TypeScript checks every use: a typo like `approval.agentName` is an error.
export type Approval = {
  id: number
  agent_name: string
  tool_name: string
  arguments: Record<string, unknown> // chosen by the AGENT: untrusted text
  status: 'pending' | 'approved' | 'rejected' | 'expired' | 'executed' | 'failed'
  result: unknown
  error: string | null
  created_at: string // ISO time, e.g. "2026-12-13T06:50:44Z"
  expires_at: string
  decided_at: string | null
}

export type AuditCheck = {
  intact: boolean
  entries: number
  first_bad_id: number | null
  problem: string | null
}

// An HTTP error with its status code, so the UI can react per code
// (401 -> log out, 409 -> already decided, ...).
export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

// Every request goes to /api/..., which the Vite proxy forwards to AgentGuard.
async function request<T>(path: string, adminKey: string, method = 'GET'): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { Authorization: `Bearer ${adminKey}` },
    })
  } catch {
    throw new ApiError(0, 'AgentGuard is not reachable')
  }
  if (!response.ok) {
    // FastAPI puts the reason in {"detail": "..."}. If the body is not JSON, use the code.
    const body = await response.json().catch(() => null)
    const detail = typeof body?.detail === 'string' ? body.detail : `HTTP ${response.status}`
    throw new ApiError(response.status, detail)
  }
  return (await response.json()) as T
}

export function listApprovals(adminKey: string, status?: 'pending'): Promise<Approval[]> {
  return request<Approval[]>(status ? `/approvals?status=${status}` : '/approvals', adminKey)
}

export function approve(adminKey: string, id: number): Promise<Approval> {
  return request<Approval>(`/approvals/${id}/approve`, adminKey, 'POST')
}

export function reject(adminKey: string, id: number): Promise<Approval> {
  return request<Approval>(`/approvals/${id}/reject`, adminKey, 'POST')
}

export function verifyAudit(adminKey: string): Promise<AuditCheck> {
  return request<AuditCheck>('/audit/verify', adminKey)
}

// One audit log entry (AuditRead in app/schemas.py). The Live tab is built from these.
export type AuditEntry = {
  id: number
  created_at: string
  actor: string   // "agent:support_bot_ab12", "admin", "system", "unknown"
  action: string  // "tool_call.denied", "tool_call.completed", ...
  target: string  // usually the tool name: chosen by the AGENT, so untrusted text
  outcome: string
  details: Record<string, unknown>
}

// Newest `limit` entries; with afterId, only the entries NEWER than it (live polling).
export function listAudit(adminKey: string, afterId?: number, limit = 500): Promise<AuditEntry[]> {
  const after = afterId === undefined ? '' : `&after_id=${afterId}`
  return request<AuditEntry[]>(`/audit?limit=${limit}${after}`, adminKey)
}
