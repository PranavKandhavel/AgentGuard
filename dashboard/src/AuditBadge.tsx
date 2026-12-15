import { useCallback, useEffect, useState } from 'react'
import { verifyAudit, type AuditCheck } from './api'

type Props = {
  adminKey: string
}

// Phase 7 in the UI: is the hash chain of the audit log still intact?
// Checked when the page opens and on click (it recomputes the WHOLE chain).
export function AuditBadge({ adminKey }: Props) {
  const [check, setCheck] = useState<AuditCheck | null>(null)
  const [failed, setFailed] = useState(false)

  const run = useCallback(async () => {
    try {
      setCheck(await verifyAudit(adminKey))
      setFailed(false)
    } catch {
      setFailed(true)
    }
  }, [adminKey])

  useEffect(() => {
    run()
  }, [run])

  let text = 'Verifying chain…'
  let className = 'badge'
  if (failed) {
    text = 'Audit unreachable'
    className += ' bad'
  } else if (check?.intact) {
    text = `Chain intact · ${check.entries}`
    className += ' good'
  } else if (check) {
    text = `TAMPERED at #${check.first_bad_id ?? '?'}`
    className += ' bad'
  }

  return (
    <button className={className} onClick={run} title="Recompute the audit hash chain">
      <i className="badge-dot" />
      {text}
    </button>
  )
}
