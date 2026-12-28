import { addItem, fromHit, useBasket } from './basket.js'

export const clock = (seconds) => {
  const s = Math.floor(seconds), h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60
  return `${h ? `${h}:${String(m).padStart(2, '0')}` : m}:${String(s % 60).padStart(2, '0')}`
}
export const day = (iso) => new Date(iso).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
export const videoName = (video) => `${video.camera}, ${day(video.at)} (${clock(video.seconds)})`

export const Error_ = ({ children }) => (children ? <p className="error" role="alert">{children}</p> : null)

export const Empty = ({ title, children }) => (
  <div className="empty">
    <h2>{title}</h2>
    {children}
  </div>
)

export const VideoPicker = ({ videos, value, onChange }) => (
  <label className="picker">
    Video
    <select value={value} onChange={(event) => onChange(event.target.value)}>
      {videos.map((video) => <option key={video.id} value={video.id}>{videoName(video)}</option>)}
    </select>
  </label>
)

/** Finds and alerts, each with a picture and a way into the player. */
export function Hits({ hits, onOpen, extra }) {
  const picked = useBasket()
  return (
    <ul className="hits">
      {hits.map((hit, i) => (
        <li key={`${hit.clip}-${i}`}>
          <button type="button" className="hit" onClick={() => onOpen(hit.video_id, hit.start)}>
            <img src={hit.poster || `/frame/${hit.video_id}?at=${hit.start}`} alt="" loading="lazy" />
            <span>
              <strong>{hit.label}{hit.match === 'unsure' ? ' (unsure, several people look like this)' : hit.match ? ` (${hit.match} match)` : ''}</strong>
              <small>{hit.camera}, {day(hit.at)}</small>
            </span>
          </button>
          <button type="button" className="quiet pick" disabled={picked.some((item) => item.key === hit.clip)} onClick={() => addItem(fromHit(hit))}>
            {picked.some((item) => item.key === hit.clip) ? 'In the report' : 'Add to report'}
          </button>
          {extra?.(hit)}
        </li>
      ))}
    </ul>
  )
}
