import { useEffect, useState } from 'react'

type Proposal = {
  id: number; rule_id: number; platform: string; account_id: string; ad_id: string; action: string
  before_value: string; after_value: string; status: string; created_at: string
  guardrail: { verdict: 'allow' | 'clamp' | 'deny'; reason: string | null; requested: string } | null
  reason: { metric: string; actual: number; op: string; threshold: number; window_days: number; window_end: string }
}

const STATUSES = ['', 'PROPOSED', 'DRY_RUN', 'APPROVED', 'REJECTED', 'DONE', 'BLOCKED', 'FAILED', 'UNKNOWN']
const fmt = (v: string) => (/^\d+$/.test(v) ? `¥${Number(v).toLocaleString('ja-JP')}` : v)
const reasonText = (r: Proposal['reason']) =>
  `${r.metric.toUpperCase()} ${r.window_days} ngày đến ${r.window_end} = ${r.actual.toLocaleString('ja-JP')} ${r.op} ${r.threshold.toLocaleString('ja-JP')}`

export default function Proposals() {
  const [status, setStatus] = useState('PROPOSED')
  const [rows, setRows] = useState<Proposal[]>([])
  const [reload, setReload] = useState(0)
  const [error, setError] = useState('')
  const [killSwitch, setKillSwitch] = useState<boolean | null>(null)

  useEffect(() => {
    fetch('/api/kill-switch').then((r) => r.json()).then((k) => setKillSwitch(k.on))
  }, [reload])

  async function toggleKillSwitch() {
    const res = await fetch('/api/kill-switch', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ on: !killSwitch }),
    })
    setKillSwitch((await res.json()).on)
  }

  async function decide(id: number, verb: 'approve' | 'reject') {
    const res = await fetch(`/api/proposals/${id}/${verb}`, { method: 'POST' })
    setError(res.ok ? '' : `${verb} #${id}: ${(await res.json()).detail}`)
    setReload((n) => n + 1)
  }

  useEffect(() => {
    let ignore = false
    const q = status ? `?status=${status}` : ''
    fetch(`/api/proposals${q}`).then((r) => r.json()).then((list: Proposal[]) => { if (!ignore) setRows(list) })
    return () => { ignore = true }
  }, [status, reload])

  return (
    <section>
      <div className="controls">
        <label>Trạng thái
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            {STATUSES.map((s) => <option key={s} value={s}>{s || 'Tất cả'}</option>)}
          </select>
        </label>
        {killSwitch !== null && (
          <button className={killSwitch ? 'kill on' : 'kill'} onClick={toggleKillSwitch}>
            Kill switch: {killSwitch ? 'BẬT — executor đang dừng' : 'tắt'}
          </button>
        )}
      </div>
      <p className="as-of">{rows.length} đề xuất</p>
      {error && <p className="error">{error}</p>}
      <table>
        <thead>
          <tr><th>#</th><th>Ad</th><th>Hành động</th><th>Trước</th><th>Sau</th><th>Lý do</th><th>Rule</th><th>Trạng thái</th><th>Guardrail</th><th></th></tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.id}>
              <td>{p.id}</td><td>{p.ad_id}</td><td>{p.action}</td><td>{fmt(p.before_value)}</td><td>{fmt(p.after_value)}{p.guardrail?.verdict === 'clamp' && ` (clamp từ ${fmt(p.guardrail.requested)})`}</td>
              <td>{reasonText(p.reason)}</td><td>#{p.rule_id}</td><td>{p.status}</td><td>{p.guardrail?.reason ?? ''}</td>
              <td>{p.status === 'PROPOSED' && <>
                <button onClick={() => decide(p.id, 'approve')}>Approve</button>{' '}
                <button onClick={() => decide(p.id, 'reject')}>Reject</button>
              </>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
