import { useEffect, useMemo, useState } from 'react'
import { api, useAction } from './api.js'
import Ask from './Ask.jsx'
import { addItem, fromMoment } from './basket.js'
import { clock, Error_, VideoPicker } from './bits.jsx'
import { heatPicture } from './heat.js'
import Player, { COLOURS } from './Player.jsx'
import Summary from './Summary.jsx'

const IDEAS = ['person', 'car', 'truck', 'box', 'bag']
const WORD = /^[\p{L}\p{N}_ '-]{2,40}$/u

function progress(search) {
  if (search.status === 'done') return ''
  if (search.status === 'failed') return 'Stopped before the end'
  return search.total && search.done ? `Looking, ${Math.round((100 * search.done) / search.total)}%` : 'Waiting its turn'
}

function Lane({ search, colour, play, seconds, hidden, onToggle, onSeek, onRetry, onRemove }) {
  const span = (from, to) => ({ left: `${(100 * from) / seconds}%`, width: `${Math.max((100 * (to - from)) / seconds, 0.25)}%`, background: colour })
  const counts = play?.zones.map((zone) => zone.text).join(', ')
  const note = play?.note && play.note[0].toUpperCase() + play.note.slice(1)
  const said = [progress(search), counts && (search.status === 'done' ? counts : `so far ${counts}`), note,
    search.status === 'done' && play && !play.tracks.length && 'Not seen'].filter(Boolean).join('. ')
  return (
    <li className="lane" style={{ '--thing': colour }}>
      <label>
        <input type="checkbox" checked={!hidden} onChange={onToggle} />
        <span className="swatch" style={{ background: colour }} />
        {search.word}
      </label>
      <div
        className="strip"
        title="Click to play from here"
        onClick={(event) => {
          const box = event.currentTarget.getBoundingClientRect()
          onSeek((seconds * (event.clientX - box.left)) / box.width)
        }}
      >
        {play?.tracks.map((track, i) => <i key={i} style={span(track[0][0] / play.fps, track.at(-1)[0] / play.fps)} />)}
        {play?.zones.flatMap((zone) => zone.marks.map((mark) => <b key={`${zone.name}-${mark}`} style={{ left: `${(100 * mark) / seconds}%` }} />))}
      </div>
      {said && <span className="said">{said}</span>}
      <span className="actions">
        {play?.tracks.length > 0 && (
          <button type="button" className="quiet" onClick={() => onSeek(play.tracks[0][0][0] / play.fps)}>First seen {clock(play.tracks[0][0][0] / play.fps)}</button>
        )}
        {search.status === 'failed' && <button type="button" className="quiet" onClick={onRetry}>Retry</button>}
        <button type="button" className="quiet" onClick={onRemove}>{search.status === 'done' || search.status === 'failed' ? 'Remove' : 'Stop'}</button>
      </span>
    </li>
  )
}

/** The drawing data of every search on this video, kept up to date while any of them runs. */
function usePlays(searches) {
  const [plays, setPlays] = useState({})
  const key = searches.map((s) => `${s.id}:${s.word}:${s.status}:${s.done}`).join()
  const running = searches.some((s) => s.status !== 'done' && s.status !== 'failed')
  useEffect(() => {
    let live = true, timer
    const read = async () => {
      const got = await Promise.all(searches.map((s) => api(`/searches/${s.id}/play`).catch(() => null)))
      if (!live) return
      setPlays(Object.fromEntries(got.filter(Boolean).map((play, i) => [play.word, play])))
      timer = setTimeout(read, running ? 4000 : 8000)  // zones and second looks change after a scan ends
    }
    read()
    return () => { live = false; clearTimeout(timer) }
  }, [key])
  return plays
}

export default function Search({ videos, video, onVideo, zones, monitors, searches, refresh, jump, seek, open, ask }) {
  const [words, setWords] = useState('')
  const [hidden, setHidden] = useState([])
  const [boxes, setBoxes] = useState(true)
  const [heatOn, setHeatOn] = useState(false)
  const action = useAction()
  const mine = searches.filter((search) => search.video_id === video.id)
  const shapes = zones.filter((zone) => zone.camera === video.camera)
  const plays = usePlays(mine)
  // by place in this video's list, so two things never share a colour until all are used
  const found = mine.map((search, i) => ({ search, play: plays[search.word], colour: COLOURS[i % COLOURS.length] }))
  const things = found.filter((f) => f.play && !hidden.includes(f.search.word)).map((f) => ({ ...f.play, colour: f.colour }))
  const heat = useMemo(() => (heatOn ? heatPicture(things) : null), [heatOn, plays, hidden, video.id])

  const look = (list) => action.run(async () => {
    const bad = list.find((word) => !WORD.test(word))
    if (bad) throw new Error(`"${bad}" is not a thing to look for. Use 2 to 40 letters or numbers, such as "forklift".`)
    for (const word of list) await api('/searches', { method: 'POST', body: { video_id: video.id, word } })
    await refresh()
  })

  return (
    <div className="search">
      <section className="work">
        <VideoPicker videos={videos} value={video.id} onChange={onVideo} />
        <Player
          key={video.id}
          videoId={video.id}
          jump={jump}
          onKeep={(seconds) => addItem(fromMoment(video, seconds))}
          shapes={shapes}
          things={things}
          boxes={boxes}
          heat={heat}
        />
        <div className="layers" role="group" aria-label="What to draw on the video">
          <label><input type="checkbox" checked={boxes} onChange={(e) => setBoxes(e.target.checked)} /> Boxes</label>
          <label><input type="checkbox" checked={heatOn} onChange={(e) => setHeatOn(e.target.checked)} /> Heatmap</label>
          {heatOn && (things.some((thing) => thing.tracks.length)
            ? <span className="scale">less <i /> more time spent, for the things ticked below</span>
            : <span className="scale">Nothing to show yet: look for something first.</span>)}
        </div>
        <form
          className="bar"
          onSubmit={async (event) => {
            event.preventDefault()
            const list = words.split(',').map((word) => word.trim()).filter(Boolean)
            if (await look(list)) setWords('')
          }}
        >
          <input value={words} onChange={(event) => setWords(event.target.value)} placeholder="What to look for, several with commas" aria-label="What to look for" required />
          <button disabled={action.busy}>Look</button>
        </form>
        <div className="ideas" aria-label="Quick picks">
          {IDEAS.filter((idea) => !mine.some((search) => search.word === idea)).map((idea) => (
            <button key={idea} type="button" className="chip" disabled={action.busy} onClick={() => look([idea])}>{idea}</button>
          ))}
        </div>
        <Error_>{action.error}</Error_>
        {found.length === 0 && <p className="hint">Nothing looked for in this video yet. Name a thing above and it is boxed on the video as it is found.</p>}
        <ul className="lanes">
          {found.map(({ search, play, colour }) => (
            <Lane
              key={search.id}
              colour={colour}
              search={search}
              play={play}
              seconds={video.seconds}
              hidden={hidden.includes(search.word)}
              onToggle={() => setHidden((old) => (old.includes(search.word) ? old.filter((w) => w !== search.word) : [...old, search.word]))}
              onSeek={seek}
              onRetry={() => look([search.word])}
              onRemove={() => action.run(async () => { await api(`/searches/${search.id}`, { method: 'DELETE' }); await refresh() })}
            />
          ))}
        </ul>
        {found.length > 0 && shapes.length === 0 && <p className="hint">To count crossings or time spent somewhere, <a href="#zones">draw a zone on this camera</a>.</p>}
        <Summary key={`summary-${video.id}`} videoId={video.id} />
      </section>
      <Ask ask={ask} video={video} zones={zones} monitors={monitors} searches={searches} onOpen={open} />
    </div>
  )
}
