import { useEffect, useState } from 'react'
import DailyCharts, { type DayRow } from './DailyCharts'

type GroupBy = 'ad' | 'campaign' | 'day'
type Metrics = { impressions: number; clicks: number; cost: number; cv: number; cpa: number | null }
type Row = Metrics & { platform?: string; campaign_id?: string; ad_id?: string; day?: string }
type CpaResponse = { data_as_of: string; group_by: GroupBy; totals: Metrics; rows: Row[] }
type Account = { account_id: string; platform: string }

const KEYS: Record<GroupBy, { key: keyof Row; label: string }[]> = {
  ad: [{ key: 'campaign_id', label: 'Campaign' }, { key: 'ad_id', label: 'Ad' }],
  campaign: [{ key: 'campaign_id', label: 'Campaign' }],
  day: [{ key: 'day', label: 'Ngày' }],
}

const yen = (n: number) => `¥${n.toLocaleString('ja-JP')}`
const num = (n: number) => n.toLocaleString('ja-JP')
// No conversions: CPA is unknown. Show a dash, never 0 or ∞.
const cpaText = (cpa: number | null) => (cpa === null ? '—' : yen(cpa))
const isoDay = (d: Date) => d.toLocaleDateString('sv-SE') // YYYY-MM-DD in local time
const daysAgo = (n: number) => isoDay(new Date(Date.now() - n * 86_400_000))

async function getCpa(account: string, start: string, end: string, groupBy: GroupBy) {
  const q = new URLSearchParams({ start, end, group_by: groupBy })
  const r = await fetch(`/api/accounts/${encodeURIComponent(account)}/cpa?${q}`)
  const body = await r.json().catch(() => ({ detail: `${r.status} ${r.statusText}` })) // e.g. a 500 page
  if (!r.ok) throw new Error(typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail))
  return body as CpaResponse
}

export default function App() {
  const [accounts, setAccounts] = useState<Account[]>([])
  const [account, setAccount] = useState('')
  const [start, setStart] = useState(daysAgo(7))
  const [end, setEnd] = useState(daysAgo(1))
  const [groupBy, setGroupBy] = useState<GroupBy>('ad')
  const [data, setData] = useState<CpaResponse | null>(null)
  const [daily, setDaily] = useState<DayRow[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    fetch('/api/accounts').then((r) => r.json()).then((list: Account[]) => {
      setAccounts(list)
      if (list.length) setAccount(list[0].account_id)
    })
  }, [])

  useEffect(() => {
    if (!account) return
    // The table follows the chosen grouping; the charts always need one row per day.
    let ignore = false // a slower, older response must not overwrite a newer one
    Promise.all([getCpa(account, start, end, groupBy), getCpa(account, start, end, 'day')])
      .then(([table, byDay]) => { if (!ignore) { setData(table); setDaily(byDay.rows as DayRow[]); setError('') } })
      .catch((e: Error) => { if (!ignore) { setData(null); setDaily([]); setError(e.message) } })
    return () => { ignore = true }
  }, [account, start, end, groupBy])

  return (
    <main>
      <h1>CPA dashboard</h1>
      <div className="controls">
        <label>Account
          <select value={account} onChange={(e) => setAccount(e.target.value)}>
            {accounts.map((a) => <option key={a.account_id} value={a.account_id}>{a.account_id} ({a.platform})</option>)}
          </select>
        </label>
        <label>Từ ngày<input type="date" value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label>Đến ngày<input type="date" value={end} onChange={(e) => setEnd(e.target.value)} /></label>
        <label>Nhóm theo
          <select value={groupBy} onChange={(e) => setGroupBy(e.target.value as GroupBy)}>
            <option value="ad">Ad</option><option value="campaign">Campaign</option><option value="day">Ngày</option>
          </select>
        </label>
      </div>

      {error && <p className="error">{error}</p>}
      {data && (
        <>
          <p className="as-of">Dữ liệu cập nhật đến {new Date(data.data_as_of).toLocaleString('ja-JP', { timeZone: 'Asia/Tokyo' })} (JST)</p>
          <div className="totals">
            <div><span>Chi phí</span><strong>{yen(data.totals.cost)}</strong></div>
            <div><span>CV</span><strong>{num(data.totals.cv)}</strong></div>
            <div><span>CPA</span><strong>{cpaText(data.totals.cpa)}</strong></div>
          </div>
          <DailyCharts rows={daily} />
          {/* Columns follow the grouping the rows were fetched with, not the select: until the new response
              lands, old ad rows under campaign columns would share React keys and leave stale rows behind. */}
          <table>
            <thead>
              <tr>{KEYS[data.group_by].map((k) => <th key={k.key}>{k.label}</th>)}
                <th className="num">Impression</th><th className="num">Click</th>
                <th className="num">Chi phí</th><th className="num">CV</th><th className="num">CPA</th></tr>
            </thead>
            <tbody>
              {data.rows.map((r) => (
                <tr key={KEYS[data.group_by].map((k) => r[k.key]).join('|')}>
                  {KEYS[data.group_by].map((k) => <td key={k.key}>{r[k.key]}</td>)}
                  <td className="num">{num(r.impressions)}</td><td className="num">{num(r.clicks)}</td>
                  <td className="num">{yen(r.cost)}</td><td className="num">{num(r.cv)}</td>
                  <td className="num">{cpaText(r.cpa)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </main>
  )
}
