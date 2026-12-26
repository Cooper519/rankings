import type { Program, University } from '../types'
import { roundLabel } from './countdown'

export function download(filename: string, mime: string, content: string) {
  const url = URL.createObjectURL(new Blob([content],{type:mime}))
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export function csv(rows: (string | number)[][]) {
  return '\ufeff' + rows.map(row => row.map(value => {
    const s = String(value)
    const safe = /^[\s]*[=+@-]/.test(s) ? "'" + s : s
    return '"' + safe.replace(/"/g,'""') + '"'
  }).join(',')).join('\r\n')
}

const escapeIcs = (text: string) => text.replace(/([\\,;])/g,'\\$1').replace(/\r?\n|\r/g,'\\n')

// RFC 5545 按 UTF-8 字节折行，保留长项目名和中文，不在字符中间截断。
function foldLine(line: string) {
  const encoder = new TextEncoder()
  let size = 0, result = ''
  for (const char of line) {
    const length = encoder.encode(char).length
    if (size + length > 75) { result += '\r\n '; size = 1 }
    result += char
    size += length
  }
  return result
}

export function calendar(programs: Program[], schools?: Record<string,University>) {
  const lines = ['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//RankingSelect//Deadlines//ZH']
  const stamp = new Date().toISOString().replace(/[-:]/g,'').split('.')[0]+'Z'
  for (const p of programs) for (const d of p.deadlines) {
    const label = [schools?.[p.universityId]?.name.en, p.program, roundLabel(d),
      d.beforeDate ? '须在此日前提交' : '申请截止'].filter(Boolean).join(' · ')
    lines.push('BEGIN:VEVENT',
      'UID:'+encodeURIComponent(JSON.stringify([p.id,p.cycleId,d.date,d.rawApplicantGroup || d.applicantGroup,d.round]))+'@rankingselect',
      'DTSTAMP:'+stamp,'DTSTART;VALUE=DATE:'+d.date.replace(/-/g,''),
      'SUMMARY:'+escapeIcs(label))
    if (p.sourceUrl) lines.push('URL:'+p.sourceUrl.replace(/[\r\n]/g,''))
    lines.push('BEGIN:VALARM','TRIGGER:-P7D','ACTION:DISPLAY','DESCRIPTION:'+escapeIcs(label),'END:VALARM','END:VEVENT')
  }
  lines.push('END:VCALENDAR','')
  return lines.map(foldLine).join('\r\n')
}
