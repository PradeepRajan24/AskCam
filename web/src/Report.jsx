import { useState } from 'react'
import { useAction } from './api.js'
import { removeItem, setNote, useBasket } from './basket.js'
import { day, Empty, Error_ } from './bits.jsx'

const escape = (text) => String(text).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

// pictures and clips are put inside the file, so it opens anywhere without this app
async function inside(url) {
  const response = await fetch(url).catch(() => null)
  if (!response?.ok) return null
  const blob = await response.blob()
  return new Promise((done) => {
    const reader = new FileReader()
    reader.onload = () => done(reader.result)
    reader.readAsDataURL(blob)
  })
}

async function page(title, about, items) {
  const parts = []
  for (const [i, item] of items.entries()) {
    const [poster, clip] = await Promise.all([inside(item.poster), inside(item.clip)])
    parts.push(`<section><h2>${i + 1}. ${escape(item.label)}</h2><p class="when">${escape(item.camera)}, ${escape(day(item.at))}</p>
${clip ? `<video controls preload="metadata" src="${clip}"${poster ? ` poster="${poster}"` : ''}></video>` : poster ? `<img src="${poster}" alt="">` : ''}
${clip ? '' : '<p class="when">The clip is no longer available.</p>'}
${item.note ? `<p class="note">${escape(item.note)}</p>` : ''}</section>`)
  }
  return `<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>${escape(title)}</title>
<style>body{font:15px/1.5 system-ui,sans-serif;max-width:46rem;margin:2rem auto;padding:0 1rem;color:#1b1f27}h1{margin-bottom:.2rem}.when{color:#5b6474;margin:.2rem 0 .6rem}video,img{width:100%;border-radius:6px}section{border-top:1px solid #dde1e8;padding:1rem 0;break-inside:avoid}.note,.about{white-space:pre-wrap}</style></head><body>
<h1>${escape(title)}</h1><p class="when">Made ${escape(day(new Date().toISOString()))}, ${items.length} item${items.length > 1 ? 's' : ''}</p>
${about ? `<p class="about">${escape(about)}</p>` : ''}${parts.join('\n')}</body></html>`
}

export default function Report() {
  const items = useBasket()
  const [title, setTitle] = useState('Incident report')
  const [about, setAbout] = useState('')
  const action = useAction()
  const sorted = [...items].sort((a, b) => a.at.localeCompare(b.at))

  const download = () => action.run(async () => {
    const url = URL.createObjectURL(new Blob([await page(title, about, sorted)], { type: 'text/html' }))
    const link = Object.assign(document.createElement('a'), { href: url, download: `${title.replace(/[^\p{L}\p{N}]+/gu, '-') || 'report'}.html` })
    link.click()
    URL.revokeObjectURL(url)
  })

  return (
    <div className="page">
      <h1>Incident report</h1>
      {items.length === 0 ? (
        <Empty title="Nothing picked yet">
          <p>Press "Add to report" under any find or alert, or "Add this moment" while watching a video in Search.</p>
          <a className="button" href="#search">Go to Search</a>
        </Empty>
      ) : (
        <>
          <div className="add">
            <label className="wide">Title<input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={120} /></label>
            <label className="wide">What happened<textarea rows={3} value={about} onChange={(e) => setAbout(e.target.value)} maxLength={4000} /></label>
            <button type="button" disabled={action.busy} onClick={download}>{action.busy ? 'Building…' : 'Download report'}</button>
            <p className="hint">One file with the clips inside, in time order. Anyone you send it to can see the footage.</p>
          </div>
          <Error_>{action.error}</Error_>
          <ul className="picked">
            {sorted.map((item) => (
              <li key={item.key}>
                <img src={item.poster} alt="" />
                <div>
                  <strong>{item.label}</strong>
                  <small>{item.camera}, {day(item.at)}</small>
                  <textarea rows={2} placeholder="Your note" aria-label={`Note for ${item.label}`} value={item.note} onChange={(e) => setNote(item.key, e.target.value)} maxLength={2000} />
                </div>
                <button type="button" className="quiet" onClick={() => removeItem(item.key)}>Remove</button>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}
