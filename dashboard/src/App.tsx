import { useCallback, useState } from 'react'
import { AuditBadge } from './AuditBadge'
import { Cursor } from './Cursor'
import { History } from './History'
import { LiveFeed } from './LiveFeed'
import { Login } from './Login'
import { PendingApprovals } from './PendingApprovals'
import { Shield } from './Shield'

type Tab = 'live' | 'pending' | 'history'

// The whole dashboard. Not logged in -> the login screen; logged in -> the console.
export default function App() {
  // The admin key lives ONLY in this state (memory). Not in localStorage:
  // any script that ever runs on this page could read localStorage.
  const [adminKey, setAdminKey] = useState<string | null>(null)
  const [tab, setTab] = useState<Tab>('live')

  // useCallback keeps the SAME function between redraws. The children list
  // it as a dependency of their useEffect; a new function every time would
  // restart their timers on every redraw.
  const logout = useCallback(() => setAdminKey(null), [])

  return (
    <>
      {/* Background grid + the spotlight that follows the mouse (pure CSS). */}
      <div className="backdrop" aria-hidden="true" />
      <Cursor />

      {adminKey === null ? (
        <Login onLogin={setAdminKey} />
      ) : (
        <div className="app">
          <header className="topbar">
            <div className="brand small">
              <Shield size={24} />
              <span>AgentGuard</span>
              <span className="live"><i />LIVE</span>
            </div>
            <nav className="tabs">
              <button className={tab === 'live' ? 'active' : ''} onClick={() => setTab('live')}>Live</button>
              <button className={tab === 'pending' ? 'active' : ''} onClick={() => setTab('pending')}>Pending</button>
              <button className={tab === 'history' ? 'active' : ''} onClick={() => setTab('history')}>History</button>
            </nav>
            <AuditBadge adminKey={adminKey} />
            <button className="ghost" onClick={logout}>Lock</button>
          </header>
          <main>
            {tab === 'live' && <LiveFeed adminKey={adminKey} onUnauthorized={logout} />}
            {tab === 'pending' && <PendingApprovals adminKey={adminKey} onUnauthorized={logout} />}
            {tab === 'history' && <History adminKey={adminKey} onUnauthorized={logout} />}
          </main>
        </div>
      )}
    </>
  )
}
