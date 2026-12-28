import { useEffect, useState } from 'react'
import Agents from './Agents.jsx'
import Alerts from './Alerts.jsx'
import Connect from './Connect.jsx'
import Dashboard from './Dashboard.jsx'
import Live from './Live.jsx'
import Report from './Report.jsx'
import { usePoll } from './api.js'
import { useAsk } from './Ask.jsx'
import { Empty, Error_ } from './bits.jsx'
import Search from './Search.jsx'
import Videos from './Videos.jsx'
import Zones from './Zones.jsx'

const TABS = ['dashboard', 'live', 'search', 'agents', 'alerts', 'zones', 'videos', 'report', 'connect']
const ICONS = {
  report: 'M6 3h9l4 4v14H6zM14 3v5h5M9 13h7M9 17h7',
  live: 'M12 10a2 2 0 1 0 0 4 2 2 0 0 0 0-4M7.8 7.8a6 6 0 0 0 0 8.4M16.2 7.8a6 6 0 0 1 0 8.4',
  dashboard: 'M4 4h7v9H4zM13 4h7v5h-7zM13 11h7v9h-7zM4 15h7v5H4z',
  connect: 'M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4',
  agents: 'M5 9h14v10H5zM12 9V5M12 5h.01M9 13h.01M15 13h.01M9 16h6',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16.5 16.5L21 21',
  alerts: 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4zM10 21h4',
  zones: 'M5 7l12-3 3 12-12 4zM5 7h.01M17 4h.01M20 16h.01M8 20h.01',
  videos: 'M3 6h12v12H3zM15 10l6-3v10l-6-3',
}
const Icon = ({ name }) => (
  <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d={ICONS[name]} />
  </svg>
)
const tabNow = () => (TABS.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'dashboard')

export default function App() {
  const [tab, setTab] = useState(tabNow)
  const [picked, setPicked] = useState(() => localStorage.getItem('video'))
  const [jump, setJump] = useState(null)
  const [preset, setPreset] = useState(null)
  const [videoData, refreshVideos, down] = usePoll('/videos')
  const [zoneData, refreshZones] = usePoll('/zones')
  const [searchData, refreshSearches] = usePoll('/searches')
  const [alerts, refreshAlerts] = usePoll('/alerts', 6000)
  const ask = useAsk()

  useEffect(() => {
    const moved = () => { setTab(tabNow()); if (tabNow() !== 'search') setJump(null) }
    window.addEventListener('hashchange', moved)
    return () => window.removeEventListener('hashchange', moved)
  }, [])

  const videos = videoData?.videos ?? []
  const zones = zoneData?.zones ?? []
  const video = videos.find((v) => v.id === picked) ?? videos[0]
  const pick = (id) => { setPicked(id); setJump(null); localStorage.setItem('video', id) }
  const seek = (at) => setJump({ at })
  const open = (id, at) => {
    pick(id)
    if (at !== undefined) seek(at)
    location.hash = 'search'
  }

  const needsVideo = (page) => (video ? page : (
    <div className="page">
      <Empty title={videoData ? 'No videos yet' : 'Loading…'}>
        {videoData && <><p>Add a recording to search it, draw zones on it and set alerts.</p><a className="button" href="#videos">Add a video</a></>}
      </Empty>
    </div>
  ))

  return (
    <>
      <nav>
        <span className="brand"><i aria-hidden="true" />Video search</span>
        {TABS.map((name) => (
          <a key={name} href={`#${name}`} aria-current={tab === name ? 'page' : undefined}>
            <Icon name={name} />
            <span>{name[0].toUpperCase() + name.slice(1)}</span>
            {name === 'alerts' && alerts?.hits.length > 0 && <span className="badge" title="Alerts raised">{alerts.hits.length}</span>}
          </a>
        ))}
      </nav>
      <main>
        <Error_>{down}</Error_>
        {tab === 'search' && needsVideo(video && <Search monitors={alerts?.monitors ?? []} videos={videos} video={video} onVideo={pick} zones={zones} searches={searchData?.searches ?? []} refresh={refreshSearches} jump={jump} seek={seek} open={open} ask={ask} />)}
        {tab === 'dashboard' && <Dashboard alerts={alerts} open={open} />}
        {tab === 'live' && <Live />}
        {tab === 'agents' && <Agents videos={videos} onOpen={open} />}
        {tab === 'alerts' && <Alerts zones={zones} alerts={alerts} refresh={refreshAlerts} open={open} preset={preset} />}
        {tab === 'zones' && needsVideo(video && <Zones videos={videos} video={video} onVideo={pick} zones={zones} refresh={async () => { await refreshZones(); refreshAlerts() }} onAlert={(id) => { setPreset(id); location.hash = 'alerts' }} />)}
        {tab === 'connect' && <Connect />}
        {tab === 'report' && <Report />}
        {tab === 'videos' && <Videos videos={videos} refresh={refreshVideos} open={open} />}
      </main>
    </>
  )
}
