import type { Deadline, Program } from '../types'
import applicantGroups from '../data/applicant-groups.json'

/** 与专业映射表共用人群名称；日历事件的唯一标识仍使用原始分组。 */
const specificGroups = new Map(Object.entries(applicantGroups))

export function groupLabel({applicantGroup,rawApplicantGroup}: {applicantGroup?:string;rawApplicantGroup?:string}) {
  const specific = rawApplicantGroup && specificGroups.get(rawApplicantGroup)
  if (specific) return specific
  if (applicantGroup === 'Unknown' && rawApplicantGroup && rawApplicantGroup !== 'unknown') return rawApplicantGroup
  return applicantGroup ? specificGroups.get(applicantGroup.toLowerCase().replace('-', '_')) || applicantGroup : ''
}

/** 部分院校在轮次说明中已完整列出申请人组和平台，只使用一次。 */
export function roundLabel(event: {applicantGroup?:string;rawApplicantGroup?:string;round?:string|null}) {
  const group = groupLabel(event)
  const round = event.round === 'Regular' ? '' : event.round
  return round?.startsWith(group) ? round : [group,round].filter(Boolean).join(' · ')
}

/** 以本地日历日相减，不把午夜按 UTC 解析，也不受夏令时跨日影响。 */
export function daysUntil(iso: string, now = new Date()) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(iso)) return NaN
  const time = Date.parse(iso + 'T00:00:00Z')
  if (!Number.isFinite(time) || new Date(time).toISOString().slice(0,10) !== iso) return NaN
  return (time - Date.UTC(now.getFullYear(),now.getMonth(),now.getDate())) / 86400000
}

/** 保留官网所写日期，不将明确要求“在此日前”的当天计入申请期。 */
export function upcoming(deadline: Deadline, days = daysUntil(deadline.date)) {
  return days > 0 || (days === 0 && !deadline.beforeDate)
}

export function nextDate(p: Program, now = new Date()) {
  return p.deadlines.filter(d => upcoming(d,daysUntil(d.date,now))).sort((a,b) => a.date.localeCompare(b.date))[0]
}

export function countdownLabel(days: number, beforeDate = false) {
  if (!Number.isFinite(days)) return '日期待定'
  if (days < 0 || (beforeDate && days === 0)) return '已截止'
  if (beforeDate) return days === 1 ? '须在明日前提交' : '距截止日 ' + days + ' 天'
  if (days === 0) return '今日截止'
  if (days === 1) return '明日截止'
  return '剩 ' + days + ' 天'
}
export function toneFor(days: number) {
  return !(days >= 0) ? 'dim' : days <= 21 ? 'soon' : 'ok'
}
