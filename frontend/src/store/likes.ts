import { useSyncExternalStore } from 'react'
import { APP_STATUSES, type AppStatus, type UserData } from '../types'

const KEY = 'rankingselect:user'
const defaults: UserData = {
  likes: [], savedPrograms: [], checklist: {}, status: {},
  settings: { language: 'zh', sortBy: 'deadline', reminders: false },
}
const listeners = new Set<() => void>()
let aliases: Record<string,string> = Object.create(null)
const canon = (id: string) => aliases[id] || id
let failure = ''
let data = read()

function strings(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(v => typeof v === 'string' && !!v.trim())
}

/** 同一学校的旧收藏合并，保留更靠后的进度；材料以稳定的项目 ID 保存。 */
function normalize(input: UserData): UserData {
  const state = Object.create(null) as UserData['status']
  for (const [raw, status] of Object.entries(input.status)) {
    const id = canon(raw)
    if (!state[id] || APP_STATUSES.indexOf(status) > APP_STATUSES.indexOf(state[id])) state[id] = status
  }
  return { ...input, likes: [...new Set(input.likes.map(canon))], status: state,
    savedPrograms: [...new Set(input.savedPrograms)] }
}

function parse(value: unknown): UserData {
  const u = value as UserData
  if (!u || !strings(u.likes) || !strings(u.savedPrograms) ||
    !u.checklist || typeof u.checklist !== 'object' || Array.isArray(u.checklist) ||
    !Object.values(u.checklist).every(strings) || !u.status || typeof u.status !== 'object' || Array.isArray(u.status) ||
    !Object.values(u.status).every(s => APP_STATUSES.includes(s)) ||
    !u.settings || !['name','deadline','added'].includes(u.settings.sortBy) ||
    typeof u.settings.language !== 'string' || typeof u.settings.reminders !== 'boolean') {
    throw new Error('备份内容不完整，原数据未修改。')
  }
  return normalize(u)
}

function read(): UserData {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return defaults
    const old = JSON.parse(raw)
    return parse({ ...defaults, ...old, settings: { ...defaults.settings, ...old.settings } })
  } catch {
    failure = '无法读取本机数据，暂时仅保存在当前页面。请先导出备份。'
    return defaults
  }
}

function update(next: UserData, restore = false) {
  if (!failure || restore) {
    try {
      localStorage.setItem(KEY, JSON.stringify(next))
      failure = ''
    } catch {
      if (restore) throw new Error('浏览器不能写入，未替换原数据。')
      failure = '本机存储不可用，离开前请导出备份。'
    }
  }
  data = next
  listeners.forEach(l => l())
}

export function bindAliases(mapping: Record<string,string>) {
  aliases = mapping
  data = normalize(data)
}
export const storageError = () => failure
export const getUser = () => data
export function subscribe(fn: () => void) {
  listeners.add(fn)
  return () => { listeners.delete(fn) }
}
export function useUser() { return useSyncExternalStore(subscribe, getUser, getUser) }
export const isLiked = (id: string) => data.likes.includes(canon(id))
function toggle(list: string[], id: string) {
  return list.includes(id) ? list.filter(v => v !== id) : [...list, id]
}
export function toggleLike(raw: string) {
  const id = canon(raw)
  const status = { ...data.status }
  if (isLiked(id)) delete status[id]
  else status[id] = status[id] || 'pending'
  update({ ...data, likes: toggle(data.likes,id), status })
}
export function toggleProgram(id: string) {
  update({ ...data, savedPrograms: toggle(data.savedPrograms,id) })
}
export const statusOf = (id: string) => data.status[canon(id)] || 'pending'
export function setStatus(id: string, status: AppStatus) {
  update({ ...data, status: { ...data.status, [canon(id)]: status } })
}
export function toggleMaterial(id: string, item: string) {
  update({ ...data, checklist: { ...data.checklist, [id]: toggle(data.checklist[id] || [], item) } })
}
export function setSettings(settings: Partial<UserData['settings']>) {
  update({ ...data, settings: { ...data.settings, ...settings } })
}
export function setSortBy(sortBy: UserData['settings']['sortBy']) { setSettings({sortBy}) }

export function backup() {
  return JSON.stringify({ format: 'rankingselect', version: 1, data }, null, 2)
}
export function decodeBackup(raw: string): UserData {
  const record = JSON.parse(raw)
  if (record?.format !== 'rankingselect' || record?.version !== 1) throw new Error('请选择 RankingSelect 的 JSON 备份。')
  const restored = parse(record.data)
  // 导入不授权桌面通知，保留本机的提醒选择。
  restored.settings = { ...restored.settings, reminders: data.settings.reminders }
  return restored
}
export function restore(input: UserData) { update(parse(input), true) }
