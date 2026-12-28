import { useState } from 'react'
import { api, useAction, usePoll } from './api.js'
import { day, Error_ } from './bits.jsx'

const URL_ = `${location.origin}/mcp`

function Snippet({ title, text }) {
  const [copied, setCopied] = useState(false)
  return (
    <div className="snippet">
      <header>
        <span>{title}</span>
        <button type="button" className="quiet" onClick={async () => { await navigator.clipboard.writeText(text); setCopied(true) }}>{copied ? 'Copied' : 'Copy'}</button>
      </header>
      <pre>{text}</pre>
    </div>
  )
}

export default function Connect() {
  const [data, refresh, down] = usePoll('/keys', 5000)
  const [name, setName] = useState('')
  const [made, setMade] = useState(null)
  const action = useAction()
  const keys = data?.keys ?? []
  const shown = made?.key ?? 'YOUR_KEY'
  const command = `claude mcp add --transport http video-search ${URL_} --header "Authorization: Bearer ${shown}"`
  const config = JSON.stringify({ mcpServers: { 'video-search': { type: 'http', url: URL_, headers: { Authorization: `Bearer ${shown}` } } } }, null, 2)

  return (
    <div className="page">
      <h1>Connect</h1>
      <p className="hint">Let an AI tool such as Claude search your videos over MCP. It can find, count, look at pictures and read alerts, and cannot change anything. What it reads goes to that tool's provider. It works from this Mac only.</p>
      <form
        className="add"
        onSubmit={async (event) => {
          event.preventDefault()
          await action.run(async () => {
            setMade(await api('/keys', { method: 'POST', body: { name } }))
            setName('')
            await refresh()
          })
        }}
      >
        <h2>New key</h2>
        <label>Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="My laptop" required maxLength={60} /></label>
        <button disabled={action.busy}>Create key</button>
      </form>
      <Error_>{action.error || down}</Error_>

      {made && <p className="notice" role="status">Copy the key now. It is not shown again.</p>}
      {made && <Snippet title="Your new key" text={made.key} />}
      <Snippet title="Claude Code: run this once" text={command} />
      <Snippet title="Other tools: MCP settings" text={config} />

      <h2>Keys</h2>
      {keys.length === 0 ? <p className="hint">No keys yet, so nothing can connect.</p> : (
        <table>
          <thead><tr><th>Name</th><th>Key</th><th>Created</th><th>Last used</th><th /></tr></thead>
          <tbody>
            {keys.map((key) => (
              <tr key={key.id}>
                <td>{key.name}</td>
                <td>{key.starts}…</td>
                <td>{day(key.made)}</td>
                <td>{key.used ? day(key.used) : 'Never'}</td>
                <td className="actions">
                  <button
                    type="button"
                    className="quiet"
                    onClick={() => window.confirm(`Revoke ${key.name}? Anything using it stops working.`) && action.run(async () => {
                      await api(`/keys/${key.id}`, { method: 'DELETE' })
                      if (made?.id === key.id) setMade(null)
                      await refresh()
                    })}
                  >
                    Revoke
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
