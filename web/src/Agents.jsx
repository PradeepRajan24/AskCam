import { useState } from 'react'
import { api, useAction, usePoll } from './api.js'
import { Error_, Hits, videoName } from './bits.jsx'

const WORKING = ['queued', 'running']

function Schedule({ daily, onNew, onChange }) {
  return (
    <span className="schedule">
      <label>Every day at <input type="time" value={daily} onChange={(e) => onChange({ daily: e.target.value, on_new: onNew })} /></label>
      <label><input type="checkbox" checked={onNew} onChange={(e) => onChange({ daily, on_new: e.target.checked })} /> On each new video</label>
    </span>
  )
}

// holds edits until saved, so the refresh every few seconds does not undo them
function SavedSchedule({ agent, onSave }) {
  const saved = { daily: agent.daily ?? '', on_new: agent.on_new }
  const [draft, setDraft] = useState(null)
  const shown = draft ?? saved
  const changed = shown.daily !== saved.daily || shown.on_new !== saved.on_new
  return (
    <>
      <Schedule daily={shown.daily} onNew={shown.on_new} onChange={setDraft} />
      {changed && <button type="button" onClick={async () => { if (await onSave(shown)) setDraft(null) }}>Save schedule</button>}
    </>
  )
}

function Run({ run, onOpen, onStop, onRemove }) {
  const working = WORKING.includes(run.status)
  return (
    <li className="run">
      <header>
        <strong>{run.name}</strong>
        <span className={`state ${run.status}`}>{run.status}</span>
        <button type="button" className="quiet" onClick={working ? onStop : onRemove}>{working ? 'Stop' : 'Remove'}</button>
      </header>
      {run.report && <p className="report">{run.report}</p>}
      {run.status === 'done' && run.proof.length === 0 && <p className="hint">No proof was linked to this report, so check it yourself.</p>}
      {run.proof.length > 0 && (
        <details>
          <summary>Proof: {run.proof.length} clip{run.proof.length > 1 ? 's' : ''}</summary>
          <Hits hits={run.proof.map((card) => ({ ...card, label: `[${card.n}] ${card.label}` }))} onOpen={onOpen} />
        </details>
      )}
      <details>
        <summary>What it was asked to do</summary>
        <p className="report">{run.job}</p>
      </details>
      {run.steps.length > 0 && (
        <details open={working}>
          <summary>{run.steps.length} step{run.steps.length > 1 ? 's' : ''}</summary>
          <ol>
            {run.steps.map((step, i) => <li key={i}><code>{step.call}</code><small>{step.result}</small></li>)}
          </ol>
        </details>
      )}
    </li>
  )
}

export default function Agents({ videos, onOpen }) {
  const [data, refresh, down] = usePoll('/agents')
  const [name, setName] = useState('')
  const [job, setJob] = useState('')
  const [chosen, setChosen] = useState([])
  const [when, setWhen] = useState({ daily: '', on_new: false })
  const action = useAction()
  const call = (url, method, body) => action.run(async () => { await api(url, { method, body }); await refresh() })
  const agents = data?.agents ?? []

  return (
    <div className="page">
      <h1>Agents</h1>
      <Error_>{action.error || down}</Error_>

      {data?.runs.length > 0 && (
        <>
          <h2>Reports</h2>
          <ul className="runs">
            {data.runs.map((run) => (
              <Run key={run.id} run={run} onOpen={onOpen} onStop={() => call(`/runs/${run.id}/stop`, 'POST')} onRemove={() => call(`/runs/${run.id}`, 'DELETE')} />
            ))}
          </ul>
        </>
      )}
      {agents.length > 0 && (
        <>
          <h2>Saved agents</h2>
          {data && !data.ready && <p className="notice">No GPU pod is connected. You can save agents now; they run once a pod is up.</p>}
          <ul className="rows">
            {agents.map((agent) => (
              <li key={agent.id}>
                <span>
                  <strong>{agent.name}</strong><small className="clamp">{agent.job}</small>
                  <SavedSchedule agent={agent}
                    onSave={(next) => call(`/agents/${agent.id}/schedule`, 'PUT', { daily: next.daily || null, on_new: next.on_new })} />
                </span>
                <span className="actions">
                  <button type="button" disabled={!data.ready || action.busy} title={data.ready ? '' : 'Needs the GPU pod'} onClick={() => call(`/agents/${agent.id}/run`, 'POST')}>Run</button>
                  <button type="button" className="quiet" onClick={() => window.confirm(`Delete ${agent.name} and its past reports?`) && call(`/agents/${agent.id}`, 'DELETE')}>Delete</button>
                </span>
              </li>
            ))}
          </ul>
        </>
      )}

      {data && (
        <details className="more" open={agents.length === 0}>
          <summary>Make a new agent</summary>
          <form
            className="add"
            onSubmit={async (event) => {
              event.preventDefault()
              const saved = await action.run(async () => {
                await api('/agents', { method: 'POST', body: { name, job, video_ids: chosen, daily: when.daily || null, on_new: when.on_new } })
                await refresh()
              })
              if (saved) { setName(''); setJob(''); setChosen([]); setWhen({ daily: '', on_new: false }) }
            }}
          >
            <h2>New agent</h2>
            <label className="wide">Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="Evening loading check" required maxLength={60} /></label>
            <label className="wide">Job, in your own words
              <textarea value={job} onChange={(e) => setJob(e.target.value)} rows={3} required minLength={3} maxLength={2000} placeholder="Count the sacks that went over the belt and tell me anything unusual." />
            </label>
            <label className="wide">Videos it may use (none picked means all)
              <select multiple size={5} value={chosen} onChange={(e) => setChosen([...e.target.selectedOptions].map((o) => o.value))}>
                {videos.map((video) => <option key={video.id} value={video.id}>{videoName(video)}</option>)}
              </select>
            </label>
            <div className="wide">
              <Schedule daily={when.daily} onNew={when.on_new} onChange={setWhen} />
              <p className="hint">Leave both empty to run it only by hand. Schedules work while the app is open and need the GPU pod up at that time.</p>
            </div>
            <button disabled={action.busy}>Save agent</button>
          </form>
        </details>
      )}
    </div>
  )
}
