import { useEffect, useRef, useState } from 'react'

export const COLOURS = ['#ffb020', '#19d3ff', '#ff5cc8', '#ff6b4a', '#a78bff', '#ffe34d']

// where a thing is at picture n, moving smoothly between the pictures either side
function boxAt(track, n) {
  if (n < track[0][0] - 0.5 || n > track.at(-1)[0] + 0.5) return null
  const next = track.findIndex((p) => p[0] >= n)
  if (next === -1) return track.at(-1).slice(1)
  if (next === 0) return track[0].slice(1)
  const a = track[next - 1], b = track[next]
  if (b[0] - a[0] > 3) return null
  const share = (n - a[0]) / (b[0] - a[0])
  return a.slice(1).map((v, i) => v + (b[i + 1] - v) * share)
}

function paint(video, canvas, things, shapes, heat, boxes) {
  const pen = canvas.getContext('2d')
  const w = (canvas.width = video.videoWidth || 640), h = (canvas.height = video.videoHeight || 360)
  const size = Math.max(Math.round(w / 48), 11)
  pen.lineWidth = Math.max(w / 360, 2)
  pen.font = `500 ${size}px 'IBM Plex Sans', sans-serif`
  const label = (text, x, y, colour) => {
    pen.fillStyle = colour
    pen.fillRect(x, y - size - 3, pen.measureText(text).width + 8, size + 3)
    pen.fillStyle = '#111'
    pen.fillText(text, x + 4, y - 4)
  }
  if (heat) pen.drawImage(heat, 0, 0, w, h)
  for (const thing of boxes ? things : []) {
    for (const track of thing.tracks) {
      const box = boxAt(track, video.currentTime * thing.fps)
      if (!box) continue
      pen.strokeStyle = thing.colour
      pen.strokeRect(box[0] * w, box[1] * h, box[2] * w, box[3] * h)
      label(thing.word, box[0] * w, box[1] * h, thing.colour)
    }
  }
  for (const shape of shapes) {
    const at = shape.points.map(([x, y]) => [x * w, y * h])
    pen.beginPath()
    at.forEach(([x, y], i) => (i ? pen.lineTo(x, y) : pen.moveTo(x, y)))
    if (at.length > 2) pen.closePath()
    pen.strokeStyle = pen.fillStyle = shape.name ? '#fff' : '#ff5a4d'
    pen.stroke()
    for (const [x, y] of at) pen.fillRect(x - 3, y - 3, 6, 6)
    if (shape.name) label(shape.name, at[0][0], at[0][1], '#fff')
  }
}

/** The video with boxes and zones drawn over it. drawing is "area", "line" or null. */
export default function Player({ videoId, things = [], shapes = [], drawing = null, onDrawn, jump, onKeep, heat = null, boxes = true }) {
  const video = useRef(), canvas = useRef(), start = useRef(null), live = useRef({})
  const [broken, setBroken] = useState(false)
  const [draft, setDraft] = useState([])
  live.current = { things, heat, boxes, shapes: draft.length ? [...shapes, { name: '', points: draft }] : shapes }

  useEffect(() => {
    let id
    const frame = () => {
      if (video.current && canvas.current) paint(video.current, canvas.current, live.current.things, live.current.shapes, live.current.heat, live.current.boxes)
      id = requestAnimationFrame(frame)
    }
    frame()
    return () => cancelAnimationFrame(id)
  }, [])

  useEffect(() => { setBroken(false); setDraft([]) }, [videoId, drawing])
  useEffect(() => { if (drawing) video.current.pause() }, [drawing])

  useEffect(() => {
    if (!jump) return
    const element = video.current
    const go = () => {
      element.currentTime = Math.max(jump.at - 1, 0)
      element.play().catch(() => {})
      element.scrollIntoView({ block: 'nearest' })
    }
    if (element.readyState) go()
    else element.addEventListener('loadedmetadata', go, { once: true })
    return () => element.removeEventListener('loadedmetadata', go)
  }, [jump, videoId])

  // as fractions of the picture, which sits inside the element with black bars when the shapes differ
  const spot = (event) => {
    const element = canvas.current, box = element.getBoundingClientRect()
    const scale = Math.min(box.width / element.width, box.height / element.height)
    const w = element.width * scale, h = element.height * scale
    return [(event.clientX - box.left - (box.width - w) / 2) / w, (event.clientY - box.top - (box.height - h) / 2) / h]
      .map((v) => Math.min(Math.max(v, 0), 1))
  }
  const outline = (a, b) => (drawing === 'area' ? [a, [b[0], a[1]], b, [a[0], b[1]]] : [a, b])

  return (
    <>
      <div className="stage">
        <video ref={video} src={`/video/${videoId}`} controls muted preload="metadata" onError={() => setBroken(true)} />
        <canvas
          ref={canvas}
          className={drawing ? 'drawing' : ''}
          onPointerDown={(event) => {
            if (!drawing) return
            event.currentTarget.setPointerCapture(event.pointerId)
            start.current = spot(event)
            setDraft([])
          }}
          onPointerMove={(event) => { if (start.current) setDraft(outline(start.current, spot(event))) }}
          onPointerCancel={() => { start.current = null; setDraft([]) }}
          onPointerUp={(event) => {
            if (!start.current) return
            const from = start.current, to = spot(event)
            const points = Math.hypot(to[0] - from[0], to[1] - from[1]) > 0.02 ? outline(from, to) : []
            start.current = null
            setDraft(points)
            onDrawn(points)
          }}
        />
      </div>
      {onKeep && !broken && <button type="button" className="quiet keep" onClick={() => onKeep(video.current.currentTime)}>Add this moment to the report</button>}
      {broken && <p className="error" role="alert">This browser cannot play this video. Convert it to H.264 MP4 and add it again. Scans still work on it.</p>}
    </>
  )
}
