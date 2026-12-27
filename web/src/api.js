import { useEffect, useRef, useState } from 'react'

const GONE = 'The app is not answering. Start it again with: uv run python -m vs.web'

export async function api(url, { method = 'GET', body } = {}) {
  const json = body && !(body instanceof FormData)
  const response = await fetch(url, {
    method,
    headers: json ? { 'Content-Type': 'application/json' } : undefined,
    body: json ? JSON.stringify(body) : body,
  }).catch(() => { throw new Error(GONE) })
  const data = await response.json().catch(() => ({ detail: 'Something went wrong. See the terminal.' }))
  if (!response.ok) throw new Error(Array.isArray(data.detail) ? data.detail[0].msg : data.detail)
  return data
}

/** Reads url now and every few seconds. Re-renders only when the answer changes. */
export function usePoll(url, every = 3000) {
  const [state, setState] = useState({ data: null, error: '' })
  const again = useRef(() => {})
  useEffect(() => {
    let live = true, timer, last = ''
    const read = async () => {
      clearTimeout(timer)
      try {
        const data = await api(url)
        const text = JSON.stringify(data)
        if (live && text !== last) { last = text; setState({ data, error: '' }) }
      } catch (error) {
        last = ''
        if (live) setState((old) => ({ ...old, error: error.message }))
      }
      if (live) { clearTimeout(timer); timer = setTimeout(read, every) }
    }
    again.current = read
    read()
    return () => { live = false; clearTimeout(timer) }
  }, [url, every])
  return [state.data, () => again.current(), state.error]
}

/** Runs an action, holding on to whether it is running and why it failed. */
export function useAction() {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const run = async (work) => {
    setBusy(true)
    setError('')
    try { await work(); return true } catch (failure) { setError(failure.message); return false } finally { setBusy(false) }
  }
  return { busy, error, run, clear: () => setError('') }
}
