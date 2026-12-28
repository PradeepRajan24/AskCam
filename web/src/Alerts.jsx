import { useState } from 'react'
import { api, useAction } from './api.js'
import { Empty, Error_, Hits } from './bits.jsx'
import Notify from './Notify.jsx'

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
const WHEN = { '': ['Every day', []], weekdays: ['Weekdays', [0, 1, 2, 3, 4]], weekends: ['Weekends', [5, 6]], ...Object.fromEntries(DAYS.map((d, i) => [d, [`${d} only`, [i]]])) }

const lasting = (minutes) => (minutes < 1 ? `${Math.round(minutes * 60)} s` : `${minutes} min`)
const hours = (m) => [m.from && `${m.from} to ${m.to}`, m.days.length > 0 && m.days.map((d) => DAYS[d]).join(', ')].filter(Boolean).join(', ')

export default function Alerts({ zones, alerts, refresh, open, preset }) {
  const areas = zones.filter((zone) => zone.points.length > 2)
  const [form, setForm] = useState({ word: '', missing: false, zone: preset ?? '', minutes: 10, from: '', to: '', days: '' })
  const action = useAction()
  const set = (key) => (event) => setForm((old) => ({ ...old, [key]: event.target.value }))
  const zone = areas.find((a) => String(a.id) === String(form.zone)) ?? areas[0]

  return (
    <div className="page">
      <h1>Alerts</h1>
      {alerts?.monitors.length > 0 && (
        <>
          <h2>Raised ({alerts.hits.length})</h2>
          {alerts.hits.length === 0 && <p className="hint">Nothing has set these rules off.</p>}
          <Hits hits={alerts.hits} onOpen={open} />
          {alerts.doubtful.length > 0 && (
            <details>
              <summary>Left out as probably something else ({alerts.doubtful.length})</summary>
              <Hits hits={alerts.doubtful} onOpen={open} />
            </details>
          )}
          <h2>Rules</h2>
          <table>
            <thead><tr><th>When</th><th>Camera</th><th>State</th><th /></tr></thead>
            <tbody>
              {alerts.monitors.map((m) => (
                <tr key={m.id}>
                  <td>{m.word} {m.missing ? 'is missing from' : 'is in'} {m.zone}{m.minutes > 0 && ` for ${lasting(m.minutes)}`}{hours(m) && `, ${hours(m)}`}</td>
                  <td>{m.camera}</td>
                  <td>{m.note || 'Watching all its videos'}</td>
                  <td>
                    <button type="button" className="quiet" onClick={() => action.run(async () => { await api(`/monitors/${m.id}`, { method: 'DELETE' }); await refresh() })}>Remove</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      {alerts?.monitors.length > 0 && areas.length > 0 && <h2>Add a rule</h2>}
      {areas.length === 0 ? (
        <Empty title="An alert watches an area">
          <p>Draw an area on a camera first, then say what should or should not be in it.</p>
          <a className="button" href="#zones">Draw an area</a>
        </Empty>
      ) : (
        <form
          className="sentence"
          onSubmit={(event) => {
            event.preventDefault()
            action.run(async () => {
              await api('/monitors', { method: 'POST', body: { word: form.word.trim(), zone_id: zone.id, missing: form.missing, minutes: Number(form.minutes), from_time: form.from || null, to_time: form.to || null, days: WHEN[form.days][1] } })
              setForm((old) => ({ ...old, word: '' }))
              await refresh()
            })
          }}
        >
          Alert me when
          <input value={form.word} onChange={set('word')} placeholder="forklift" aria-label="Thing" required minLength={2} maxLength={40} />
          <select value={form.missing ? 'out' : 'in'} onChange={(event) => setForm((old) => ({ ...old, missing: event.target.value === 'out' }))} aria-label="In or missing">
            <option value="in">is in</option>
            <option value="out">is missing from</option>
          </select>
          <select value={zone.id} onChange={set('zone')} aria-label="Area">
            {areas.map((a) => <option key={a.id} value={a.id}>{a.name} on {a.camera}</option>)}
          </select>
          for
          <input type="number" min="0" max="1440" step="any" value={form.minutes} onChange={set('minutes')} aria-label="Minutes" required />
          minutes or more{Number(form.minutes) === 0 && ' (any time at all)'}
          , only from
          <input type="time" value={form.from} onChange={set('from')} aria-label="From" required={Boolean(form.to)} />
          to
          <input type="time" value={form.to} onChange={set('to')} aria-label="To" required={Boolean(form.from)} />
          on
          <select value={form.days} onChange={set('days')} aria-label="Days">
            {Object.entries(WHEN).map(([key, [label]]) => <option key={key} value={key}>{label}</option>)}
          </select>
          <button disabled={action.busy}>Add alert</button>
        </form>
      )}
      <Error_>{action.error}</Error_>

      <Notify />
    </div>
  )
}
