import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'

export type DayRow = { day: string; cost: number; cv: number; cpa: number | null }

// One measure per chart, never two y-axes. Same x axis, so the two read as a pair.
const SERIES = '#257de0'
const GRID = '#e5e5e5'
const TEXT_2 = '#666666'
const yenShort = (n: number) => (n >= 10_000 ? `¥${Math.round(n / 1000).toLocaleString('ja-JP')}k` : `¥${n.toLocaleString('ja-JP')}`)
const yen = (n: number | null) => (n === null ? '—' : `¥${n.toLocaleString('ja-JP')}`)
const axis = { stroke: GRID, tick: { fill: TEXT_2, fontSize: 12 }, tickLine: false }

function Panel({ title, children }: { title: string; children: React.ReactElement }) {
  return (
    <figure className="chart">
      <figcaption>{title}</figcaption>
      <ResponsiveContainer width="100%" height={220}>{children}</ResponsiveContainer>
    </figure>
  )
}

export default function DailyCharts({ rows }: { rows: DayRow[] }) {
  const data = rows.map((r) => ({ ...r, label: r.day.slice(5) })) // MM-DD
  return (
    <div className="charts">
      <Panel title="Chi phí theo ngày">
        <BarChart data={data} margin={{ top: 8, right: 8, left: 8, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" {...axis} />
          <YAxis tickFormatter={yenShort} {...axis} axisLine={false} width={64} />
          <Tooltip formatter={(v) => [yen(v as number), 'Chi phí']} labelFormatter={(_, p) => p?.[0]?.payload.day} />
          <Bar dataKey="cost" fill={SERIES} maxBarSize={24} radius={[4, 4, 0, 0]} />
        </BarChart>
      </Panel>
      <Panel title="CPA theo ngày (ngày không có CV để trống)">
        <LineChart data={data} margin={{ top: 8, right: 8, left: 8, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke={GRID} />
          <XAxis dataKey="label" {...axis} />
          <YAxis tickFormatter={yenShort} {...axis} axisLine={false} width={64} />
          <Tooltip formatter={(v) => [yen(v as number | null), 'CPA']} labelFormatter={(_, p) => p?.[0]?.payload.day} />
          {/* connectNulls=false: a day without CV is a gap, never drawn as 0. Dots keep lone points visible. */}
          <Line dataKey="cpa" stroke={SERIES} strokeWidth={2} connectNulls={false}
                dot={{ r: 4, fill: SERIES, stroke: '#fff', strokeWidth: 2 }} isAnimationActive={false} />
        </LineChart>
      </Panel>
    </div>
  )
}
