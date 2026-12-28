import { useEffect, useState } from 'react'
import { api, useAction } from './api.js'
import { Error_, Hits } from './bits.jsx'

/** The question and its answer live here so that changing tabs does not lose them. */
export function useAsk() {
  const [question, setQuestion] = useState('')
  const [here, setHere] = useState(true)
  const [answer, setAnswer] = useState(null)
  const action = useAction()

  const send = (body, again = false) => action.run(async () => {
    const data = await api('/ask', { method: 'POST', body: { ...body, again } })
    setAnswer({ ...data, body })
  })

  // while scans run, keep asking until the answer is complete
  useEffect(() => {
    if (!answer?.pending) return
    const timer = setTimeout(() => send(answer.body, true), 6000)
    return () => clearTimeout(timer)
  }, [answer])

  return { question, setQuestion, here, setHere, answer, setAnswer, action, send }
}

const EXAMPLES = ['How many boxes are there?', 'Can you find any forklifts?', 'Are there any bags?']

export default function Ask({ ask, video, onOpen }) {
  const { question, setQuestion, here, setHere, answer, setAnswer, action, send } = ask
  const similar = (hit) => action.run(async () => {
    const data = await api(`/similar/${hit.track_id}`)
    setAnswer({ text: data.hits.length ? 'Possible matches for that person.' : 'That person was not found anywhere else.', hits: data.hits })
  })

  return (
    <aside className="ask">
      <h2>Ask</h2>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          setAnswer(null)
          send({ question, video_id: here ? video.id : null })
        }}
      >
        <input value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="How long was there no forklift?" aria-label="Question" required />
        <button disabled={action.busy}>Ask</button>
        <fieldset>
          <legend>Look in</legend>
          <label><input type="radio" name="scope" checked={here} onChange={() => setHere(true)} /> this video</label>
          <label><input type="radio" name="scope" checked={!here} onChange={() => setHere(false)} /> all videos</label>
        </fieldset>
      </form>
      <Error_>{action.error}</Error_>
      {!answer && !action.busy && (
        <div className="try">
          <p>Try asking</p>
          {EXAMPLES.map((example) => <button key={example} type="button" onClick={() => setQuestion(example)}>{example}</button>)}
        </div>
      )}
      {action.busy && !answer && <p role="status" className="hint">Reading the question and checking the finds. This can take a minute.</p>}
      {answer && (
        <div aria-live="polite">
          <p className="answer">{answer.text}</p>
          {answer.text.includes('Zones tab') && <p><a href="#zones">Open the Zones tab</a></p>}
          {answer.pending && <p className="hint">Still looking. This answer updates by itself.</p>}
          <button type="button" className="quiet" onClick={() => setAnswer(null)}>{answer.pending ? 'Stop updating' : 'Clear'}</button>
          <Hits
            hits={answer.hits}
            onOpen={onOpen}
            extra={(hit) => hit.track_id && hit.label === 'person' && <button type="button" className="quiet" onClick={() => similar(hit)}>Find this person</button>}
          />
          {[['Could not be judged', answer.unclear], ['Probably something else', answer.doubtful]].map(([title, hits]) => hits?.length > 0 && (
            <details key={title}>
              <summary>{title} ({hits.length})</summary>
              <Hits hits={hits} onOpen={onOpen} />
            </details>
          ))}
        </div>
      )}
    </aside>
  )
}
