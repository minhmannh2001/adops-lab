import { useEffect, useState } from 'react'

type Row = {
  id: number; action_id: number; at: string; actor: string | null; from_status: string | null; to_status: string
  before_value: string | null; after_value: string | null; detail: string | null
}

const jst = (iso: string) => new Date(iso).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })

// Read-only: every status change of an action, written by the database. Nothing here can edit it.
export default function Audit() {
  const [actionId, setActionId] = useState('')
  const [rows, setRows] = useState<Row[]>([])

  useEffect(() => {
    let ignore = false
    const q = actionId ? `?action_id=${actionId}` : ''
    fetch(`/api/audit${q}`).then((r) => r.json()).then((list: Row[]) => { if (!ignore) setRows(list) })
    return () => { ignore = true }
  }, [actionId])

  return (
    <section>
      <div className="controls">
        <label>Action #
          <input type="number" min="1" value={actionId} placeholder="tất cả" onChange={(e) => setActionId(e.target.value)} />
        </label>
      </div>
      <p className="as-of">{rows.length} dòng audit {actionId ? `của action #${actionId} (cũ → mới)` : '(mới nhất trước)'}</p>
      <table>
        <thead>
          <tr><th>Thời điểm (JST)</th><th>Action</th><th>Ai</th><th>Trạng thái</th><th>Trước</th><th>Sau</th><th>Chi tiết</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{jst(r.at)}</td><td>#{r.action_id}</td><td>{r.actor ?? ''}</td>
              <td>{r.from_status ? `${r.from_status} → ` : ''}{r.to_status}</td>
              <td>{r.before_value ?? ''}</td><td>{r.after_value ?? ''}</td><td>{r.detail ?? ''}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
