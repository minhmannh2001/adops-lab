import { useEffect, useState } from 'react'

type Metrics = { impressions: number; clicks: number; cost: number; cv: number; cpa: number | null }
type AdRow = Metrics & { platform: string; campaign_id: string; ad_id: string }
type CpaResponse = { data_as_of: string; totals: Metrics; ads: AdRow[] }
type Account = { account_id: string; platform: string }

const yen = (n: number) => `¥${n.toLocaleString('ja-JP')}`
const num = (n: number) => n.toLocaleString('ja-JP')
// No conversions: CPA is unknown. Show a dash, never 0 or ∞.
const cpaText = (cpa: number | null) => (cpa === null ? '—' : yen(cpa))
const isoDay = (d: Date) => d.toLocaleDateString('sv-SE') // YYYY-MM-DD in local time
const daysAgo = (n: number) => isoDay(new Date(Date.now() - n * 86_400_000))

export default function App() {
  const [accounts, setAccounts] = useState<Account[]>([])
  const [account, setAccount] = useState('')
  const [start, setStart] = useState(daysAgo(7))
  const [end, setEnd] = useState(daysAgo(1))
  const [data, setData] = useState<CpaResponse | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    fetch('/api/accounts').then((r) => r.json()).then((list: Account[]) => {
      setAccounts(list)
      if (list.length) setAccount(list[0].account_id)
    })
  }, [])

  useEffect(() => {
    if (!account) return
    const q = new URLSearchParams({ start, end })
    fetch(`/api/accounts/${encodeURIComponent(account)}/cpa?${q}`).then(async (r) => {
      const body = await r.json()
      if (r.ok) { setData(body); setError('') } else { setData(null); setError(body.detail) }
    })
  }, [account, start, end])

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
          <table>
            <thead>
              <tr><th>Campaign</th><th>Ad</th><th className="num">Impression</th><th className="num">Click</th>
                <th className="num">Chi phí</th><th className="num">CV</th><th className="num">CPA</th></tr>
            </thead>
            <tbody>
              {data.ads.map((a) => (
                <tr key={a.ad_id}>
                  <td>{a.campaign_id}</td><td>{a.ad_id}</td>
                  <td className="num">{num(a.impressions)}</td><td className="num">{num(a.clicks)}</td>
                  <td className="num">{yen(a.cost)}</td><td className="num">{num(a.cv)}</td>
                  <td className="num">{cpaText(a.cpa)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!data.ads.length && <p>Không có dữ liệu trong khoảng ngày này.</p>}
        </>
      )}
    </main>
  )
}
