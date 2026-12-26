import { useEffect, useState } from 'react'
import { HashRouter, Routes, Route, useLocation, useNavigationType } from 'react-router-dom'
import Nav from './components/Nav'
import Home from './pages/Home'
import Ranking from './pages/Ranking'
import Programs, { ProgramDetail } from './pages/Programs'
import Me from './pages/Me'
import University from './pages/University'
import Compare from './pages/Compare'
import DataStatus from './pages/DataStatus'
import { DrawerProvider } from './store/drawer'
import { storageError, useUser } from './store/likes'
import { DataContext, loadData, type DataSource } from './hooks/useData'
import { useDeadlineReminders } from './hooks/useDeadlineReminders'

function Workspace({data}: {data: DataSource}) {
  const user = useUser()
  useDeadlineReminders(data, user)
  // 全站共用本地日期，浏览器跨午夜或从后台恢复后重算筛选和倒计时。
  const [today, setToday] = useState(() => new Date().toDateString())
  useEffect(() => {
    const tick = () => setToday(new Date().toDateString())
    const timer = window.setInterval(tick, 60_000)
    document.addEventListener('visibilitychange', tick)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', tick)
    }
  },[])
  const {pathname} = useLocation()
  const action = useNavigationType()
  useEffect(() => {
    if (action !== 'POP') window.scrollTo(0,0)
  }, [pathname])
  return <DataContext.Provider value={{...data,today}}>
    <Nav/>
    {storageError() && <p role="alert" className="wrap notice">{storageError()}</p>}
    <DrawerProvider>
      <main id="main">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/ranking" element={<Ranking />} />
          <Route path="/programs" element={<Programs />} />
          <Route path="/program/:id" element={<ProgramDetail />} />
          <Route path="/university/:id" element={<University key={pathname}/>} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/me" element={<Me />} />
          <Route path="/data-status" element={<DataStatus />} />
          <Route path="*" element={<Home />} />
        </Routes>
      </main>
    </DrawerProvider>
  </DataContext.Provider>
}

export default function App() {
  const [data,setData] = useState<DataSource>()
  const [error,setError] = useState('')
  const [attempt,setAttempt] = useState(0)
  useEffect(() => {
    let active = true
    loadData().then(result => { if (active) setData(result) })
      .catch(e => { if (active) setError(String(e.message || e)) })
    return () => { active = false }
  },[attempt])
  if (!data) return <div className="wrap loading" role={error?'alert':'status'}>
    <h1>RankingSelect</h1>
    {error ? <><p>数据加载失败，请检查网络或稍后重试。</p><p>{error}</p>
      <button className="mbtn solid" onClick={() => {setError('');setAttempt(n => n+1)}}>重新加载</button></> :
      <><p>正在读取榜单与项目…</p><div className="skeleton"/></>}
  </div>
  return <HashRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
    <Workspace data={data}/>
  </HashRouter>
}
