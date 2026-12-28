import { useState } from 'react'
import { usePoll } from './api.js'
import { clock, day, Empty, Error_, Hits } from './bits.jsx'

function Hours({ hours, word }) {
  const rows = hours.filter((h) => word in h.average)
  const top = Math.max(...rows.map((h) => h.average[word]), 0.01)
  const label = (h) => `${String(h).padStart(2, '0')}:00`
  return (
    <>
      <div className="chart" role="img" aria-label={`Average ${word} visible by hour of day`}>
        <span className="top">{top}</span>
        {Array.from({ length: 24 }, (_, hour) => {
          const row = rows.find((h) => h.hour === hour)
          return (
            <div key={hour} className="column" title={row ? `${label(hour)}: ${row.average[word]} on average, ${clock(row.watched)} recorded` : `${label(hour)}: nothing recorded`}>
              <i style={{ height: row ? `${Math.max((100 * row.average[word]) / top, 1.5)}%` : 0 }} />
              <small>{hour % 3 === 0 ? hour : ''}</small>
            </div>
          )
        })}
      </div>
      <details>
        <summary>Show as a table</summary>
        <table>
          <thead><tr><th>Hour</th><th>Average visible</th><th>Recorded</th></tr></thead>
          <tbody>{rows.map((h) => <tr key={h.hour}><td>{label(h.hour)}</td><td>{h.average[word]}</td><td>{clock(h.watched)}</td></tr>)}</tbody>
        </table>
      </details>
    </>
  )
}

const Table = ({ title, head, rows, none }) => (
  <section>
    <h2>{title}</h2>
    {rows.length === 0 ? <p className="hint">{none}</p> : (
      <table>
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{cell}</td>)}</tr>)}</tbody>
      </table>
    )}
  </section>
)

export default function Dashboard({ alerts, open }) {
  const [date, setDate] = useState('')
  const [data, , down] = usePoll(date ? `/dashboard?day=${date}` : '/dashboard', 10000)
  const [chosen, setChosen] = useState('')
  if (!data) return <div className="page"><Error_>{down}</Error_><p className="hint">Loading…</p></div>
  const word = data.things.includes(chosen) ? chosen : data.things.includes('person') ? 'person' : data.things[0]
  const hits = (alerts?.hits ?? []).filter((hit) => !date || hit.at.startsWith(date))
  const tiles = [['Videos', data.totals.videos], ['Footage', clock(data.totals.seconds)], ['Things looked for', data.things.length], ['Alerts raised', hits.length]]

  return (
    <div className="page">
      <div className="heading">
        <h1>Dashboard</h1>
        <label>Day
          <select value={date} onChange={(e) => setDate(e.target.value)}>
            <option value="">All days</option>
            {data.days.map((d) => <option key={d} value={d}>{new Date(`${d}T12:00:00`).toLocaleDateString(undefined, { dateStyle: 'medium' })}</option>)}
          </select>
        </label>
      </div>
      <Error_>{down}</Error_>
      <dl className="tiles">{tiles.map(([name, value]) => <div key={name}><dt>{name}</dt><dd>{value}</dd></div>)}</dl>

      <h2>Latest alerts</h2>
      {hits.length === 0 ? <p className="hint">No alerts. <a href="#alerts">Set a rule</a> to watch an area.</p> : <Hits hits={hits.slice(0, 3)} onOpen={open} />}

      {!word ? (
        <Empty title="Nothing has been looked for yet">
          <p>Search a video for something, such as "person" or "box", and its numbers appear here.</p>
          <a className="button" href="#search">Search a video</a>
        </Empty>
      ) : (
        <>
          <section className="panel">
            <div className="heading">
              <h2>Busiest hours: how many of "{word}" are in view, on average</h2>
              <select value={word} onChange={(e) => setChosen(e.target.value)} aria-label="Thing to chart">
                {data.things.map((thing) => <option key={thing}>{thing}</option>)}
              </select>
            </div>
            <Hours hours={data.hours} word={word} />
          </section>
          <div className="two">
            <Table title="Line crossings" head={['Line', 'Camera', 'Thing', 'Crossed']} none="Draw a counting line in Zones to see crossings."
              rows={data.lines.map((l) => [l.zone, l.camera, l.word, l.crossed])} />
            <Table title="Time spent in areas" head={['Area', 'Camera', 'Thing', 'Time there', 'Video length']} none="Draw an area in Zones to see time spent."
              rows={data.areas.map((a) => [a.zone, a.camera, a.word, clock(a.seconds), clock(a.of)])} />
          </div>
          <Table title="Most seen at one moment" head={['Camera', 'Recorded', 'Thing', 'Most']} none="Nothing seen."
            rows={[...data.seen].sort((a, b) => b.most - a.most).map((s) => [
              <button type="button" className="quiet" onClick={() => open(s.video_id)}>{s.camera}</button>, day(s.at), s.word, s.most])} />
        </>
      )}
    </div>
  )
}
