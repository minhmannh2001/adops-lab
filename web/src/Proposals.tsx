import { useEffect, useState } from 'react'

type Proposal = {
  id: number; rule_id: number; platform: string; account_id: string; ad_id: string; action: string
  before_value: string; after_value: string; status: string; created_at: string
  reason: { metric: string; actual: number; op: string; threshold: number; window_days: number; window_end: string }
}

const STATUSES = ['', 'PROPOSED', 'DRY_RUN', 'APPROVED', 'REJECTED', 'DONE', 'BLOCKED', 'FAILED', 'UNKNOWN']
const fmt = (v: string) => (/^\d+$/.test(v) ? `¥${Number(v).toLocaleString('ja-JP')}` : v)
const reasonText = (r: Proposal['reason']) =>
  `${r.metric.toUpperCase()} ${r.window_days} ngày đến ${r.window_end} = ${r.actual.toLocaleString('ja-JP')} ${r.op} ${r.threshold.toLocaleString('ja-JP')}`

// Read-only for now: Approve/Reject come with the executor (#12).
export default function Proposals() {
  const [status, setStatus] = useState('PROPOSED')
  const [rows, setRows] = useState<Proposal[]>([])

  useEffect(() => {
    let ignore = false
    const q = status ? `?status=${status}` : ''
    fetch(`/api/proposals${q}`).then((r) => r.json()).then((list: Proposal[]) => { if (!ignore) setRows(list) })
    return () => { ignore = true }
  }, [status])

  return (
    <section>
      <div className="controls">
        <label>Trạng thái
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            {STATUSES.map((s) => <option key={s} value={s}>{s || 'Tất cả'}</option>)}
          </select>
        </label>
      </div>
      <p className="as-of">{rows.length} đề xuất</p>
      <table>
        <thead>
          <tr><th>Ad</th><th>Hành động</th><th>Trước</th><th>Sau</th><th>Lý do</th><th>Rule</th><th>Trạng thái</th></tr>
        </thead>
        <tbody>
          {rows.map((p) => (
            <tr key={p.id}>
              <td>{p.ad_id}</td><td>{p.action}</td><td>{fmt(p.before_value)}</td><td>{fmt(p.after_value)}</td>
              <td>{reasonText(p.reason)}</td><td>#{p.rule_id}</td><td>{p.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
