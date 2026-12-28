import { api, useAction, usePoll } from './api.js'
import { day, Error_ } from './bits.jsx'

export default function Summary({ videoId }) {
  const [data, refresh, down] = usePoll(`/videos/${videoId}/summary`, 3000)
  const action = useAction()
  if (!data) return <Error_>{down}</Error_>
  return (
    <section className="summary">
      <div className="heading">
        <h2>Summary</h2>
        <button type="button" className={data.text ? 'quiet' : ''} disabled={data.working || action.busy}
          onClick={() => action.run(async () => { await api(`/videos/${videoId}/summary`, { method: 'POST' }); await refresh() })}>
          {data.working ? 'Writing…' : data.text ? 'Write again' : 'Summarise this video'}
        </button>
      </div>
      <Error_>{action.error || data.error}</Error_>
      {data.working && <p className="hint" role="status">Looking through the video. This can take a few minutes on this Mac.</p>}
      {data.text ? (
        <>
          {data.text.split(/\n\s*\n/).map((paragraph, i) => <p key={i}>{paragraph}</p>)}
          <small>Written {day(data.made)} by {data.by}. It saw a few pictures and the counts, not the whole video.</small>
        </>
      ) : !data.working && <p className="hint">A few paragraphs on what this video shows. Search for things first and their counts are used too.</p>}
    </section>
  )
}
