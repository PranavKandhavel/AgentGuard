import { useCallback, useState } from 'react'
import { AuditBadge } from './AuditBadge'
import { History } from './History'
import { Login } from './Login'
import { PendingApprovals } from './PendingApprovals'

type Tab = 'pending' | 'history'

// The whole dashboard. Not logged in -> the login form; logged in -> tabs.
export default function App() {
  // The admin key lives ONLY in this state (memory). Not in localStorage:
  // any script that ever runs on this page could read localStorage.
  const [adminKey, setAdminKey] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('pending')

  // useCallback keeps the SAME function between redraws. The children list
  // it as a dependency of their useEffect; a new function every time would
  // restart their timers on every redraw.
  const logout = useCallback(() => setAdminKey(null), [])

  if (adminKey === null) {
    return <Login onLogin={setAdminKey} />
  }

  return (
    <div className="app">
      <header>
        <h1>AgentGuard</h1>
        <nav>
          <button className={tab === 'pending' ? 'active' : ''} onClick={() => setTab('pending')}>Pending</button>
          <button className={tab === 'history' ? 'active' : ''} onClick={() => setTab('history')}>History</button>
        </nav>
        <AuditBadge adminKey={adminKey} />
        <button onClick={logout}>Log out</button>
      </header>
      <main>
        {tab === 'pending'
          ? <PendingApprovals adminKey={adminKey} onUnauthorized={logout} />
          : <History adminKey={adminKey} onUnauthorized={logout} />}
      </main>
    </div>
  )
}
