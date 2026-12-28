import { useState } from 'react'
import { api, useAction, usePoll } from './api.js'
import { Error_ } from './bits.jsx'

const CHANNELS = {
  slack: ['Slack', 'Create an incoming webhook in Slack and paste it here.', [['webhook', 'Webhook address', 'password']]],
  email: ['Email', 'Your mail server. For Gmail use smtp.gmail.com, port 587 and an app password.', [
    ['host', 'Server'], ['port', 'Port'], ['user', 'User'], ['password', 'Password', 'password'], ['from', 'From'], ['to', 'To']]],
  whatsapp: ['WhatsApp', 'Sent through Twilio, which needs an account and a WhatsApp sender there.', [
    ['sid', 'Account SID'], ['token', 'Auth token', 'password'], ['from', 'From number'], ['to', 'To number']]],
}

function Channel({ id, saved, refresh }) {
  const [title, help, fields] = CHANNELS[id]
  const [values, setValues] = useState({})
  const [sent, setSent] = useState(false)
  const action = useAction()
  const run = (work) => action.run(async () => { setSent(false); await work(); await refresh() })

  return (
    <details className="channel">
      <summary>{title}<span className={saved.set ? 'state done' : 'state'}>{saved.set ? 'on' : 'off'}</span></summary>
      <p className="hint">{help}</p>
      <form className="add" onSubmit={(event) => { event.preventDefault(); run(async () => { await api(`/notify/${id}`, { method: 'PUT', body: values }); setValues({}) }) }}>
        {fields.map(([key, label, type]) => (
          <label key={key}>{label}
            <input type={type ?? 'text'} autoComplete="off" value={values[key] ?? saved.fields[key] ?? ''}
              placeholder={type && saved.set ? 'saved, type to replace' : ''}
              onChange={(e) => setValues((old) => ({ ...old, [key]: e.target.value }))} />
          </label>
        ))}
        <button disabled={action.busy}>Save</button>
        {saved.set && <button type="button" className="quiet" disabled={action.busy} onClick={() => run(async () => { await api(`/notify/${id}/test`, { method: 'POST' }); setSent(true) })}>Send a test</button>}
        {saved.set && <button type="button" className="quiet" onClick={() => run(() => api(`/notify/${id}`, { method: 'DELETE' }))}>Turn off</button>}
      </form>
      {sent && <p className="hint" role="status">Test message sent.</p>}
      <Error_>{action.error}</Error_>
    </details>
  )
}

export default function Notify() {
  const [data, refresh, down] = usePoll('/notify', 10000)
  return (
    <>
      <h2>Send to me</h2>
      <p className="hint">New alerts and finished agent reports are sent while the app is open. Camera names, times and report text leave this Mac for the service you pick.</p>
      <Error_>{data?.error || down}</Error_>
      {data && Object.keys(CHANNELS).map((id) => <Channel key={id} id={id} saved={data.channels[id]} refresh={refresh} />)}
    </>
  )
}
