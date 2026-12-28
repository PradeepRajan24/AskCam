import { useState } from 'react'
import { api, useAction, usePoll } from './api.js'
import { Empty, Error_ } from './bits.jsx'

const EMPTY = { name: '', url: '', minutes: 5, keep_hours: 24 }

function Camera({ camera, stamp, call }) {
  const state = !camera.on ? ['off', ''] : camera.sending ? ['recording', 'done'] : ['connecting', 'queued']
  return (
    <li className="camera">
      {camera.sending
        ? <img src={`/cameras/${camera.id}/picture?t=${stamp}`} alt={`Live picture from ${camera.name}`} />
        : <div className="blank">{camera.on ? camera.note || 'Waiting for a picture…' : 'Stopped'}</div>}
      <header><strong>{camera.name}</strong><span className={`state ${state[1]}`}>{state[0]}</span></header>
      <small>{camera.address}</small>
      <small>
        {camera.recorded} piece{camera.recorded === 1 ? '' : 's'} of {camera.minutes} min, kept {camera.keep_hours} h
        {camera.waiting > 0 && ` · ${camera.waiting} waiting to be checked`}
      </small>
      <span className="actions">
        <button type="button" className="quiet" onClick={() => call(`/cameras/${camera.id}`, 'PUT', { on: !camera.on })}>{camera.on ? 'Stop' : 'Start'}</button>
        <button type="button" className="quiet" onClick={() => window.confirm(`Remove ${camera.name}? What it recorded stays in Videos until you delete it there.`) && call(`/cameras/${camera.id}`, 'DELETE')}>Remove</button>
      </span>
    </li>
  )
}

export default function Live() {
  const [data, refresh, down] = usePoll('/cameras', 2000)
  const [form, setForm] = useState(EMPTY)
  const action = useAction()
  const set = (key) => (event) => setForm((old) => ({ ...old, [key]: event.target.value }))
  const call = (url, method, body) => action.run(async () => { await api(url, { method, body }); await refresh() })
  const cameras = data?.cameras ?? []

  return (
    <div className="page">
      <h1>Live cameras</h1>
      <Error_>{action.error || down}</Error_>

      {data && cameras.length === 0 ? (
        <Empty title="No cameras yet">
          <p>Use the stream address from your camera or recorder. A phone with an IP camera app works for trying it out.</p>
        </Empty>
      ) : (
        <ul className="cameras">{cameras.map((camera) => <Camera key={camera.id} camera={camera} stamp={Math.floor(Date.now() / 2000)} call={call} />)}</ul>
      )}
      <form
        className="add"
        onSubmit={async (event) => {
          event.preventDefault()
          const saved = await action.run(async () => {
            await api('/cameras', { method: 'POST', body: { ...form, minutes: Number(form.minutes), keep_hours: Number(form.keep_hours) } })
            await refresh()
          })
          if (saved) setForm(EMPTY)
        }}
      >
        <h2>Add a camera</h2>
        <label>Name<input value={form.name} onChange={set('name')} placeholder="Front gate" required maxLength={60} /></label>
        <label className="wide">Address<input type="password" autoComplete="off" value={form.url} onChange={set('url')} placeholder="rtsp://user:password@192.168.1.20:554/stream" required maxLength={500} /></label>
        <label>Piece length (minutes)<input type="number" min="1" max="30" value={form.minutes} onChange={set('minutes')} required /></label>
        <label>Keep for (hours)<input type="number" min="1" max="720" value={form.keep_hours} onChange={set('keep_hours')} required /></label>
        <button disabled={action.busy}>Start recording</button>
        <p className="hint">Each piece becomes a video you can search and set alerts on, so results arrive a piece behind. An alert that needs more minutes than a piece is long will never fire. Recording stops when the app is closed.</p>
      </form>
    </div>
  )
}
