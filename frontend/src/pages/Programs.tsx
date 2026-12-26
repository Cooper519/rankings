import { useMemo, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Search } from 'lucide-react'
import { information, useData } from '../hooks/useData'
import { fold, matches } from '../data/search'
import { nextDate } from '../utils/countdown'
import { useUser } from '../store/likes'
import ProgramCard, { SaveProgram, hasRequirement, requirementText, timing } from '../components/ProgramCard'
import LikeButton from '../components/LikeButton'
import AdmissionGuide from '../components/AdmissionGuide'
import CountdownPill from '../components/Countdown'

export function ProgramDetail() {
  const { id = '' } = useParams()
  const { byProgramId, unis, canonicalById } = useData()
  const p = Object.prototype.hasOwnProperty.call(byProgramId,id) ? byProgramId[id] : undefined
  if (!p) return <div className="wrap empty">未找到当前周期的项目。 <Link to="/programs">返回项目库</Link></div>
  const uid = canonicalById[p.universityId] || p.universityId
  return <div className="wrap page record">
    <div className="actions">
      <Link to="/programs">硕士项目</Link> / <Link to={'/university/'+uid}>{unis[uid]?.name.en}</Link>
      <LikeButton universityId={uid}/>
      <Link className="push" to="/compare?view=programs">对比收藏项目</Link>
    </div>
    <ProgramCard p={p} detail/>
    <AdmissionGuide university={unis[uid]} cycle={p.cycleId}/>
  </div>
}

export default function Programs() {
  const { uniquePrograms: programs, programSearch, unis, canonicalById, today } = useData()
  const [params, setParams] = useSearchParams()
  const {savedPrograms} = useUser()
  const [limit,setLimit] = useState(50)
  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params)
    if (value) next.set(key,value)
    else next.delete(key)
    setLimit(50)
    setParams(next,{replace:true})
  }
  const query = params.get('q') || ''
  const subject = params.get('subject') || ''
  const country = params.get('country') || ''
  const sort = params.get('sort') || 'quality'
  const subjects = useMemo(() => [...new Set(programs.map(p => p.subject))].sort(),[programs])
  const countries = useMemo(() => [...new Set(programs.map(p => unis[p.universityId]?.country).filter(Boolean))].sort(),[programs,unis])
  const filtered = useMemo(() => {
    const needle = fold(query)
    return programs.filter(p => {
      if (country && unis[p.universityId]?.country !== country) return false
      if (subject && subject !== p.subject) return false
      if (params.has('deadline') && !p.deadlines.length) return false
      if (params.has('upcoming') && !nextDate(p)) return false
      if (params.has('requirement') && !hasRequirement(p)) return false
      if (params.has('materials') && !p.materials.length) return false
      if (params.has('fees') && !p.fees?.some(f => f.amount && f.amount !== 'unknown')) return false
      if (params.has('saved') && !savedPrograms.includes(p.id)) return false
      if (params.has('verified') && !p.verified) return false
      return matches(programSearch[p.id], needle)
    }).map(p => ({p, date: nextDate(p)?.date, score: information(p)})).sort((a,b) =>
      (sort === 'date' ? (a.date || 'z').localeCompare(b.date || 'z') : b.score - a.score) ||
      a.p.program.localeCompare(b.p.program))
  },[programs,params,query,country,subject,sort,savedPrograms,programSearch,unis,today])
  return <div className="wrap page">
    <div className="page-title"><h1>硕士项目</h1><Link to="/compare?view=programs">对比收藏项目</Link></div>
    <div className="toolbar">
      <label className="query"><Search size={18}/><input type="search" aria-label="搜索硕士项目" placeholder="学校、专业、材料或语言成绩" value={query} onChange={e => set('q',e.target.value)}/></label>
      <select className="field" aria-label="国家和地区" value={country} onChange={e => set('country',e.target.value)}>
        <option value="">全部国家和地区</option>{countries.map(c => <option key={c}>{c}</option>)}
      </select>
      <select className="field" aria-label="学科" value={subject} onChange={e => set('subject',e.target.value)}>
        <option value="">全部学科</option>{subjects.map(s => <option key={s} value={s}>{s === 'General' ? '未分类' : s}</option>)}
      </select>
      <select className="field" aria-label="排序" value={sort} onChange={e => set('sort',e.target.value)}>
        <option value="quality">资料完整优先</option><option value="date">最近截止优先</option>
      </select>
    </div>
    <div className="filters">{Object.entries({upcoming:'尚未截止',deadline:'有截止日',requirement:'有要求',materials:'有清单',fees:'有费用',verified:'已校对',saved:'已收藏'}).map(([key,label]) =>
      <label key={key}><input type="checkbox" checked={params.has(key)} onChange={e => set(key,e.target.checked?'1':'')}/>{label}</label>)}
      {!!params.size && <button className="link" onClick={() => setParams({}, {replace:true})}>清空筛选</button>}
    </div>
    <div className="result-line" role="status">找到 {filtered.length.toLocaleString()} / {programs.length.toLocaleString()} 个项目 · 部分学科按项目名分类</div>
    <section className="catalog">
      {filtered.slice(0, limit).map(({p,date}) => {
        const uid = canonicalById[p.universityId] || p.universityId
        const t = p.timeline?.find(t => ['deadline','application_deadline'].includes(t.event) && t.dateType !== 'unknown' && t.verificationStatus !== 'rejected')
        const deadline = p.deadlines.find(d => d.date === date) || p.deadlines[p.deadlines.length-1]
        return <article key={p.id}>
          <div>
            <Link className="item-title" to={'/program/'+p.id}>{p.program}</Link>
            <div className="school-line"><Link to={'/university/'+uid}>{unis[uid]?.name.en}</Link>
              <span>{unis[uid]?.country} · {p.verified ? '已核验' : '待核对'}</span></div>
            <p>{requirementText(p) || '申请要求待确认'}</p>
            {!!p.materials.length && <Link className="link" to={'/program/'+p.id}>{p.materials.length} 项申请材料</Link>}
          </div>
          <div className="catalog-tools">
            <div className="actions"><SaveProgram p={p}/><LikeButton universityId={uid}/></div>
            {deadline ? <CountdownPill {...deadline}/> : <span className="subtle">{t ? timing(t) : '截止日期待确认'}</span>}
            {p.deadlines.length>1 && <Link className="link" to={'/program/'+p.id}>查看全部 {p.deadlines.length} 个截止日期</Link>}
          </div>
        </article>
      })}
      {!filtered.length && <p className="empty">没有符合条件的项目。试试减少筛选条件或输入英文名称。</p>}
    </section>
    {filtered.length > limit && <button className="mbtn more" onClick={() => setLimit(limit + 50)}>显示更多项目</button>}
  </div>
}
