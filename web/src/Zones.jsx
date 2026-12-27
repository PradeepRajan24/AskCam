import { useState } from 'react'
import { api, useAction } from './api.js'
import { Error_, VideoPicker } from './bits.jsx'
import Player from './Player.jsx'

const HINTS = { area: 'Drag a box over the area, on the video.', line: 'Drag a line across the path, on the video.' }

export default function Zones({ videos, video, onVideo, zones, refresh, onAlert }) {
  const [drawing, setDrawing] = useState(null)
  const [points, setPoints] = useState([])
  const [name, setName] = useState('')
  const action = useAction()
  const stop = () => { setDrawing(null); setPoints([]); setName(''); action.clear() }

  return (
    <div className="page">
      <h1>Zones</h1>
      <p className="hint">An area is timed and watched by alerts. A line counts what crosses it. A zone belongs to a camera and applies to all its videos.</p>
      <div className="split">
        <section>
          <VideoPicker videos={videos} value={video.id} onChange={(id) => { stop(); onVideo(id) }} />
          <Player key={video.id} videoId={video.id} shapes={zones.filter((z) => z.camera === video.camera)} drawing={drawing} onDrawn={setPoints} />
          {!drawing ? (
            <div className="bar">
              <button type="button" onClick={() => setDrawing('area')}>Draw an area</button>
              <button type="button" onClick={() => setDrawing('line')}>Draw a counting line</button>
            </div>
          ) : (
            <form
              className="bar"
              onSubmit={(event) => {
                event.preventDefault()
                action.run(async () => {
                  await api('/zones', { method: 'POST', body: { camera: video.camera, name, points } })
                  stop()
                  await refresh()
                })
              }}
            >
              {points.length === 0 ? <span>{HINTS[drawing]}</span> : <input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Name it" aria-label="Zone name" required maxLength={40} />}
              {points.length > 0 && <button disabled={action.busy}>Save</button>}
              <button type="button" className="quiet" onClick={stop}>Cancel</button>
            </form>
          )}
          <Error_>{action.error}</Error_>
        </section>
        <section>
          <h2>All zones</h2>
          {zones.length === 0 && <p className="hint">No zones yet.</p>}
          <ul className="rows">
            {zones.map((zone) => {
              const area = zone.points.length > 2
              const first = videos.find((v) => v.camera === zone.camera)
              return (
                <li key={zone.id}>
                  <span><strong>{zone.name}</strong><small>{area ? 'Area' : 'Line'} on {zone.camera}</small></span>
                  <span className="actions">
                    {first && zone.camera !== video.camera && <button type="button" className="quiet" onClick={() => { stop(); onVideo(first.id) }}>Show</button>}
                    {area && <button type="button" className="quiet" onClick={() => onAlert(zone.id)}>Add alert</button>}
                    <button
                      type="button"
                      className="quiet"
                      onClick={() => window.confirm(`Delete ${zone.name}? Alerts that use it are deleted too.`) && action.run(async () => { await api(`/zones/${zone.id}`, { method: 'DELETE' }); await refresh() })}
                    >
                      Delete
                    </button>
                  </span>
                </li>
              )
            })}
          </ul>
        </section>
      </div>
    </div>
  )
}
