import { useRef, useState } from 'react'
import { api, useAction } from './api.js'
import { clock, day, Error_ } from './bits.jsx'

const plain = (name) => name.replace(/^[0-9a-f]{8}-/, '')
const local = (ms) => new Date(ms - new Date(ms).getTimezoneOffset() * 60000).toISOString().slice(0, 19)

function AddVideo({ videos, refresh, onAdded }) {
  const [from, setFrom] = useState('file')
  const [file, setFile] = useState(null)
  const [path, setPath] = useState('')
  const [camera, setCamera] = useState('')
  const [at, setAt] = useState('')
  const picker = useRef()
  const action = useAction()

  const submit = (event) => {
    event.preventDefault()
    action.run(async () => {
      let added
      if (from === 'file') {
        const body = new FormData()
        body.set('file', file)
        body.set('camera', camera)
        body.set('started_at', at)
        added = await api('/videos/upload', { method: 'POST', body })
      } else {
        added = await api('/videos', { method: 'POST', body: { path: path.trim(), camera, started_at: at } })
      }
      setFile(null)
      setPath('')
      if (picker.current) picker.current.value = ''
      await refresh()
      onAdded(added.id)
    })
  }

  return (
    <form className="add" onSubmit={submit}>
      <h2>Add a video</h2>
      <fieldset>
        <legend>From</legend>
        <label><input type="radio" checked={from === 'file'} onChange={() => setFrom('file')} /> a file (copied in)</label>
        <label><input type="radio" checked={from === 'path'} onChange={() => setFrom('path')} /> a path on this Mac (used where it is)</label>
      </fieldset>
      {from === 'file' ? (
        <label>File
          <input
            ref={picker}
            type="file"
            accept="video/*,.mkv,.dav,.h264,.h265"
            required
            onChange={(event) => {
              const chosen = event.target.files[0]
              setFile(chosen)
              if (chosen) setAt(local(chosen.lastModified))
            }}
          />
        </label>
      ) : (
        <label>Path<input value={path} onChange={(e) => setPath(e.target.value)} placeholder="/Users/me/Movies/gate.mp4" required /></label>
      )}
      <label>Camera
        <input value={camera} onChange={(e) => setCamera(e.target.value)} list="cameras" required maxLength={80} />
        <datalist id="cameras">{[...new Set(videos.map((v) => v.camera))].map((c) => <option key={c} value={c} />)}</datalist>
      </label>
      <label>Recording started<input type="datetime-local" step="1" value={at} onChange={(e) => setAt(e.target.value)} required /></label>
      <button disabled={action.busy}>{action.busy ? 'Adding…' : 'Add video'}</button>
      <Error_>{action.error}</Error_>
    </form>
  )
}

export default function Videos({ videos, refresh, open }) {
  const [filter, setFilter] = useState('')
  const [added, setAdded] = useState(null)
  const action = useAction()
  const shown = videos.filter((v) => `${v.camera} ${v.name}`.toLowerCase().includes(filter.toLowerCase()))
  const call = (url, method) => action.run(async () => { await api(url, { method }); await refresh() })
  const fresh = videos.find((v) => v.id === added)

  return (
    <div className="page">
      <h1>Videos</h1>
      <AddVideo videos={videos} refresh={refresh} onAdded={setAdded} />
      {fresh && (
        <p className="answer" role="status">
          Added {plain(fresh.name)}. <button type="button" onClick={() => open(fresh.id)}>Search this video</button>
        </p>
      )}
      <Error_>{action.error}</Error_>
      {videos.length > 0 && (
        <>
          <input className="filter" value={filter} onChange={(e) => setFilter(e.target.value)} placeholder="Filter by camera or file name" aria-label="Filter videos" />
          <table>
            <thead><tr><th>Camera</th><th>File</th><th>Recorded</th><th>Length</th><th>People</th><th /></tr></thead>
            <tbody>
              {shown.map((v) => (
                <tr key={v.id}>
                  <td>{v.camera}</td>
                  <td className="file">{plain(v.name)}</td>
                  <td>{day(v.at)}</td>
                  <td>{clock(v.seconds)}</td>
                  <td>
                    {v.indexing ? 'Indexing…' : v.indexed ? `${v.people} appearances` : (
                      <>
                        <button type="button" className="quiet" title="Needed for questions about people. Uses the pod." onClick={() => call(`/videos/${v.id}/index`, 'POST')}>Index people</button>
                        {v.index_note && <small>{v.index_note}</small>}
                      </>
                    )}
                  </td>
                  <td className="actions">
                    <button type="button" className="quiet" onClick={() => open(v.id)}>Search</button>
                    <button
                      type="button"
                      className="quiet"
                      onClick={() => window.confirm(`Remove ${plain(v.name)} and everything found in it? A file added by path stays on your Mac.`) && call(`/videos/${v.id}`, 'DELETE')}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {shown.length === 0 && <p className="hint">No video matches that.</p>}
        </>
      )}
    </div>
  )
}
