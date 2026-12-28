import { useState } from 'react'
import Dashboard from './Dashboard'
import Proposals from './Proposals'
import Audit from './Audit'

const TABS = { dashboard: 'CPA dashboard', proposals: 'Đề xuất', audit: 'Audit' } as const

export default function App() {
  const [tab, setTab] = useState<keyof typeof TABS>('dashboard')
  return (
    <main>
      <nav className="tabs">
        {(Object.keys(TABS) as (keyof typeof TABS)[]).map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>{TABS[t]}</button>
        ))}
      </nav>
      {tab === 'dashboard' && <Dashboard />}
      {tab === 'proposals' && <Proposals />}
      {tab === 'audit' && <Audit />}
    </main>
  )
}
