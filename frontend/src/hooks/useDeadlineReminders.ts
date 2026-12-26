import { useEffect } from 'react'
import type { DataSource } from './useData'
import type { UserData } from '../types'
import { daysUntil, upcoming } from '../utils/countdown'

/** 仅在用户主动开启、站点运行时检查，按本地日期合并提醒。离线提醒交给日历。 */
export function useDeadlineReminders(data: DataSource, user: UserData) {
  useEffect(() => {
    if (!user.settings.reminders || !('Notification' in window) || Notification.permission !== 'granted') return
    const check = () => {
      const ids = new Set(user.savedPrograms)
      for (const id of user.likes) {
        if (user.status[id] && user.status[id] !== 'pending') continue
        for (const p of data.programsByUni[id] || []) ids.add(p.id)
      }
      const near = [...ids].map(id => data.byProgramId[id]).filter(p => p?.deadlines.some(d => {
        const days = daysUntil(d.date)
        return upcoming(d,days) && days <= 7
      }))
      if (!near.length) return
      const key = 'rankingselect:reminded'
      const today = new Date().toDateString()
      try {
        if (localStorage.getItem(key) === today) return
        const notification = new Notification('未来 7 天有 ' + near.length + ' 个项目截止', {
          body: near[0].program + ' · 请核对申请轮次与适用人群', tag:'rankingselect'
        })
        notification.onclick = () => { window.focus(); location.hash = '#/me' }
        localStorage.setItem(key, today)
      } catch (e) {
        console.warn(new Date().toISOString(), '系统通知不可用，请使用日历提醒', e)
      }
    }
    check()
    const timer = window.setInterval(check, 60_000)
    return () => window.clearInterval(timer)
  },[data,user])
}
