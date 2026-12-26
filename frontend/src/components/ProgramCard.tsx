import { Bookmark, Check, ExternalLink } from 'lucide-react'
import { Link } from 'react-router-dom'
import type { Program, RequirementField, TimelineEvent } from '../types'
import { toggleMaterial, toggleProgram, useUser } from '../store/likes'
import CountdownPill, { groupLabel } from './Countdown'
import { daysUntil, countdownLabel, roundLabel } from '../utils/countdown'

export function hasRequirement(p: Program) {
  return Object.values(p.requirements).some(Boolean)
}
export function requirementText(p: Program) {
  const r = p.requirements
  return [r.ielts && 'IELTS '+r.ielts, r.toefl && 'TOEFL '+r.toefl, r.gre, r.gmat,
    r.gpa && 'GPA '+r.gpa, r.language, r.academic].filter(Boolean).join(' · ')
}
export function feeText(p: Program) {
  return (p.fees || []).map(f => {
    const period: Record<string,string> = {
      per_year:'年',year:'年',per_semester:'学期',semester:'学期',one_time:'次',once:'次',
      total:'全程',programme:'全程',program:'全程',per_program:'全程',first_year:'首年',
      credit:'学分',per_20_credits:'20 学分','120_points':'120 学分',unknown:'计费周期待确认',
    }
    const amount = f.amount && Number.isFinite(Number(f.amount))
      ? [f.currency, Number(f.amount).toLocaleString('zh-CN',{maximumFractionDigits: 4})].join(' ') : '金额待确认'
    const kind = f.type === 'tuition' ? '学费' : '注册费'
    return [groupLabel(f), kind, amount + (f.period ? '/' + (period[f.period] || f.period) : ''), f.condition].filter(Boolean).join(' ')
  }).join(' · ')
}

export function SaveProgram({ p }: {p: Program}) {
  const saved = useUser().savedPrograms.includes(p.id)
  return <button className={'save-project' + (saved ? ' active' : '')} aria-pressed={saved}
    onClick={() => toggleProgram(p.id)}><Bookmark size={16} fill={saved ? 'currentColor' : 'none'} />
    {saved ? '已收藏项目' : '收藏项目'}</button>
}

const states: Record<string,string> = {
  required: '必需', optional: '可选', not_required: '不要求', unknown: '待确认',
  rolling: '滚动申请', tba: '待公布', verified: '已核验', stale: '可能过期',
  needs_review: '待核对', extracted: '待核对', rejected: '已驳回',
}
const events: Record<string,string> = {
  application_deadline: '申请截止', deadline: '申请截止', application_open: '开放申请',
  open: '开放申请', application_start: '开放申请', application_window: '申请窗口',
  document_deadline: '材料截止', documents_deadline: '材料截止', fee_deadline: '缴费截止',
  result: '公布结果', decision: '公布结果', scholarship_deadline: '奖学金截止',
  on_time_deadline: '常规提交期限', deposit_deadline: '押金截止', program_start: '开学',
  reference_deadline: '推荐信截止', transcript_deadline: '成绩单截止', funding_deadline: '资助申请截止',
  fee_waiver_deadline: '费用减免截止', payment_deadline: '缴费截止',
  exam_registration_deadline: '考试报名截止', admission_test: '入学考试',
}

export function timing(t: TimelineEvent) {
  const boundary = t.beforeDate ? ' 前' : ''
  if (t.dateType === 'range') return [t.date,t.dateEnd].filter(Boolean).join(' 至 ') + boundary
  if (t.dateType === 'month') return t.date + '（具体日期待确认）'
  return t.date ? t.date + boundary : states[t.dateType] || '待确认'
}

function Official({ href, label }: {href?: string, label: string}) {
  return href && /^https?:\/\//i.test(href)
    ? <a className="src-link" href={href} target="_blank" rel="noreferrer"><ExternalLink size={13}/>{label}</a>
    : null
}

/** 旧目录会在没有语言成绩时预填“必需”，还会给空字段分配学校首页。
 * 只展示有内容或明确免交的政策，保留项目备注及人工核验的结论。 */
function RequirementSources({ p }: { p: Program }) {
  const r = p.requirements
  const values = { language:r.language || r.ielts || r.toefl, academic:r.academic || r.gpa, gre:r.gre, gmat:r.gmat }
  const labels: Record<RequirementField,string> = { language:'语言', gre:'GRE', gmat:'GMAT', academic:'学术背景' }
  const policies: string[] = []
  const sources = new Map<string,string[]>()
  for (const key of Object.keys(labels) as RequirementField[]) {
    const status = p.requirementStatus?.[key]
    if (!values[key] && status !== 'not_required' &&
        !(status && status !== 'unknown' && (p.verified || p.requirementVerificationStatus === 'verified'))) continue
    if (status && status !== 'unknown' && states[status]) policies.push(labels[key]+'：'+states[status])
    const href = p.requirementSourceUrls?.[key] || p.requirementSourceUrl
    if (href) sources.set(href, [...(sources.get(href) || []), labels[key]])
  }
  if (p.requirementNotes && p.requirementSourceUrl && !sources.has(p.requirementSourceUrl)) {
    sources.set(p.requirementSourceUrl, ['说明'])
  }
  return <>
    {!!policies.length && <p>{policies.join(' · ')}</p>}
    {!!sources.size && <div className="actions">{Array.from(sources, ([href, names]) =>
      <Official key={href} href={href} label={names.join('、')+'来源'}/>)}</div>}
  </>
}

export default function ProgramCard({ p, detail = false }: { p: Program; detail?: boolean }) {
  const checked = useUser().checklist[p.id] || []
  const count = p.materials.filter(m => checked.includes(m)).length
  const req = requirementText(p)
  const nonExact = p.timeline?.filter(t => !['exact','range','unknown'].includes(t.dateType)) || []
  return <article className={'prog' + (detail ? ' detail' : '')}>
    <div className="prog-top">
      {detail ? <h1>{p.program}</h1> : <Link className="prog-name" to={'/program/'+p.id}>{p.program}</Link>}
      <SaveProgram p={p}/>
    </div>
    <div className="prog-sub">
      {[p.cycleId, p.subject === 'General' ? '待分类' : p.subject + (p.subjectInferred ? '（按名称分类）' : ''),p.dept,
        p.verified ? '已人工核验' : states[p.verificationStatus || ''] || '待核对'].filter(Boolean).join(' · ')}
    </div>
    {detail && <h2>申请时间</h2>}
    {detail && p.timeline?.length ? <ul className="event-list">{p.timeline.map((t,i) =>
      <li key={i}>
        <b>{events[t.event] || t.event}</b>
        <span>{roundLabel(t)}</span>
        <span>{timing(t)} {['deadline','application_deadline','window','application_window','application_period'].includes(t.event) &&
          p.deadlines.some(d => d.date === (t.dateEnd || t.date)) && t.verificationStatus !== 'rejected' &&
            <strong>{countdownLabel(daysUntil((t.dateEnd || t.date)!),t.beforeDate)}</strong>}</span>
        {t.dateType !== 'unknown' && <Official href={t.sourceUrl} label={'来源 · '+(states[t.verificationStatus] || '待核对')}/>}
      </li>)}</ul> : nonExact.map((t,i) => <p key={i}>{events[t.event] || t.event} · {timing(t)}</p>)}
    {!!p.deadlines.length && (!detail || !p.timeline?.length) && <div className="deadline-set">{p.deadlines.map((d,i) => <CountdownPill {...d} key={i}/>)}</div>}
    {!p.deadlines.length && (!p.timeline?.length || p.timeline.every(t => t.event === 'document_deadline')) &&
      <p className="subtle">申请截止日期待确认</p>}
    {detail && <h2>申请要求</h2>}
    {detail && req ? <dl className="requirements-list">
      {Object.entries({ielts:'IELTS',toefl:'TOEFL',language:'语言要求',gre:'GRE',gmat:'GMAT',gpa:'GPA',academic:'学术背景'}).map(([key,label]) => {
        const value = p.requirements[key as keyof Program['requirements']]
        return value && <div key={key}><dt>{label}</dt><dd>{value.replace(/^(GRE|GMAT) /,'').replace('optional','可选').replace('required','必需')}</dd></div>
      })}
    </dl> : <p className="requirements">{req || '具体成绩与背景要求待确认'}</p>}
    {p.requirementNotes && <p className="subtle">{p.requirementNotes}</p>}
    {detail && <RequirementSources p={p}/>}
    {(detail || p.materials.length > 0) && <section>
      <h3>申请材料{p.materials.length ? ' · ' + count + ' / ' + p.materials.length : ''}</h3>
      {p.materials.length ? <div className="mats">{p.materials.map(m => {
        const on = checked.includes(m)
        return <button type="button" key={m} aria-pressed={on} className={'mat'+(on ? ' checked':'')}
          onClick={() => toggleMaterial(p.id,m)}>{on && <Check size={14}/>} {m}</button>
      })}</div> : <p className="subtle">尚无可靠清单，请查看学校要求。</p>}
      <Official href={p.materialSourceUrl} label="材料来源"/>
    </section>}
    {detail && <h2>费用与适用人群</h2>}
    {(detail || !!p.fees?.length) && <p>{feeText(p) || '费用待确认'}</p>}
    {detail && <div className="actions">{[...new Set(p.fees?.map(f => f.sourceUrl))].map((url,i) =>
      <Official key={i} href={url} label={'费用来源 ' + (i+1)}/>)}</div>}
    <div className="actions sources">
      {p.sourceConflict ? <span className="subtle">院校与登记网址不符，项目入口待核对</span>
        : <Official href={p.sourceUrl} label="查看官方来源"/>}
      {!detail && <Link className="src-link" to={'/program/'+p.id}>查看完整项目</Link>}
      {detail && <span className="subtle">{p.updatedAt && '更新于 ' + p.updatedAt} · 请按申请身份核对官网</span>}
    </div>
    {detail && !!p.evidenceUrls?.length && <details><summary>全部来源与证据</summary>
      {p.evidenceUrls?.map(url => <div key={url}><Official href={url} label={url}/></div>)}
    </details>}
  </article>
}
