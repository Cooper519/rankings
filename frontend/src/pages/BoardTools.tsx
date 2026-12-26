import { useState } from 'react'
import { Download, CalendarDays, Bell, Upload } from 'lucide-react'
import type { Program, UserData } from '../types'
import { backup, decodeBackup, restore, setSettings, useUser } from '../store/likes'
import { calendar, download } from '../utils/export'
import { useData } from '../hooks/useData'

export default function BoardTools({ programs, exportTable }: {programs: Program[], exportTable: () => void}) {
  const [feedback,setFeedback] = useState('')
  const [pending,setPending] = useState<UserData | null>(null)
  const user = useUser()
  const { unis } = useData()
  const enabled = user.settings.reminders && 'Notification' in window && Notification.permission === 'granted'

  async function reminders() {
    if (enabled) {setSettings({reminders:false}); setFeedback('已关闭浏览器提醒。'); return}
    try {
      if ('Notification' in window && await Notification.requestPermission() === 'granted') {
        setSettings({reminders:true})
        setFeedback('打开本站时，未来 7 天内有截止日期会每天提醒一次。')
        return
      }
    } catch { /* 浏览器不支持此权限时可导出日历。 */ }
    setFeedback('无法使用浏览器通知。可在浏览器设置中授权，或导出日历设置提醒。')
  }

  async function load(file: File) {
    setFeedback('')
    setPending(null)
    try {
      const state = decodeBackup(await file.text())
      setPending(state)
    } catch { setFeedback('文件不是有效的 RankingSelect 备份，当前数据未修改。') }
  }

  return <>
    <div className="actions board-tools">
      <button className="mbtn" onClick={exportTable} disabled={!user.likes.length && !user.savedPrograms.length}><Download size={15}/>导出 CSV</button>
      <button className="mbtn" disabled={!programs.some(p=>p.deadlines.length)}
        onClick={() => download('rankingselect-deadlines.ics','text/calendar;charset=utf-8',calendar(programs,unis))}>
        <CalendarDays size={15}/>导出日历</button>
      <button className="mbtn" onClick={reminders} aria-pressed={enabled}><Bell size={15}/>{enabled?'关闭提醒':'开启提醒'}</button>
      <button className="mbtn" onClick={() => download('rankingselect.json','application/json',backup())}>备份收藏</button>
      <label className="mbtn upload"><Upload size={15}/>导入备份<input type="file" accept=".json,application/json"
        onChange={e=>{const file=e.target.files?.[0]; if (file) void load(file); e.target.value=''}}/></label>
    </div>
    <p className="subtle">收藏保存在此浏览器。浏览器提醒需打开本站，导出日历含提前 7 天的提醒。</p>
    {pending && <div role="alert" className="notice actions">
      将用备份中的 {pending.likes.length} 所院校、{pending.savedPrograms.length} 个项目及进度替换本机数据。
      <button className="mbtn solid" onClick={()=>{
        try {restore(pending);setPending(null);setFeedback('备份已恢复。')}
        catch {setFeedback('无法保存备份，请检查浏览器存储设置。')}
      }}>确认替换</button><button className="mbtn" onClick={()=>setPending(null)}>取消</button>
    </div>}
    <p role="status" className="subtle">{feedback}</p>
  </>
}
