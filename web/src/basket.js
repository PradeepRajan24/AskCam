import { useSyncExternalStore } from 'react'

// the finds picked for a report, kept in this browser
const KEY = 'report'
const read = () => { try { return JSON.parse(localStorage.getItem(KEY)) ?? [] } catch { return [] } }
let items = read()
const listeners = new Set()

function save(next) {
  items = next
  localStorage.setItem(KEY, JSON.stringify(next))
  listeners.forEach((listener) => listener())
}

export const addItem = (item) => { if (!items.some((i) => i.key === item.key)) save([...items, { note: '', ...item }]) }
export const removeItem = (key) => save(items.filter((i) => i.key !== key))
export const setNote = (key, note) => save(items.map((i) => (i.key === key ? { ...i, note } : i)))
export const useBasket = () => useSyncExternalStore((listener) => { listeners.add(listener); return () => listeners.delete(listener) }, () => items)

export const fromHit = (hit) => ({
  key: hit.clip, label: hit.label, camera: hit.camera, at: hit.at, clip: hit.clip,
  poster: hit.poster || `/frame/${hit.video_id}?at=${hit.start}`,
})

/** A moment picked while watching: the ten seconds from there. */
export function fromMoment(video, seconds) {
  const start = Math.max(0, Math.min(Math.floor(seconds), Math.floor(video.seconds) - 1))
  const end = Math.max(start + 1, Math.min(start + 10, Math.floor(video.seconds)))
  const at = new Date(new Date(video.at).getTime() + start * 1000)
  const local = new Date(at.getTime() - at.getTimezoneOffset() * 60000).toISOString().slice(0, 19)
  const clip = `/footage/${video.id}/${start}/${end}/0`
  return { key: clip, label: 'Picked while watching', camera: video.camera, at: local, clip, poster: `/frame/${video.id}?at=${start}` }
}
