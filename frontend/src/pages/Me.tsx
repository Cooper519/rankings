import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bookmark, CalendarClock, CheckSquare, Heart, ArrowRight, Inbox, ChevronRight, GripVertical } from 'lucide-react'
import { useData } from '../hooks/useData'
import { setStatus, statusOf, useUser, setSettings } from '../store/likes'
import type { AppStatus, Program } from '../types'
import { useDrawer } from '../store/drawer'
import { daysUntil, toneFor, countdownLabel, groupLabel, roundLabel, upcoming } from '../utils/countdown'
import BoardTools from './BoardTools'
import ProgramCard, { hasRequirement, requirementText } from '../components/ProgramCard'
import {csv,download} from '../utils/export'

const COLS: { key: AppStatus; name: string; dot: string }[] = [
  { key: 'pending', name: '待处理院校', dot: 'var(--ink-5)' },
  { key: 'submitted', name: '已投递', dot: 'var(--accent-2)' },
  { key: 'result', name: '出结果', dot: 'var(--warn)' },
  { key: 'offer', name: '收到 offer', dot: 'var(--ok)' },
]
const STATUS_OPT: { v: AppStatus; label: string }[] = [
  { v: 'pending', label: '待处理' },
  { v: 'submitted', label: '已投递' },
  { v: 'result', label: '出结果' },
  { v: 'offer', label: '收到 offer' },
]
const ORDER: AppStatus[] = ['pending', 'submitted', 'result', 'offer']

interface CardItem {
  uniId: string
  uniName: string
  uniCountry: string
  status: AppStatus
  programs: Program[]
  days: number
  date: string | null
  beforeDate?: boolean
  matsChecked: number
  matsTotal: number
  reqCount: number
}

export default function Me() {
  const { unis, programsByUni, byProgramId, ready, today } = useData()
  const user = useUser()
  const { open } = useDrawer()
  const [dragId, setDragId] = useState<string | null>(null)
  const [overCol, setOverCol] = useState<AppStatus | null>(null)
  function handleDrop(key: AppStatus) {
    if (dragId) setStatus(dragId,key)
    setDragId(null)
    setOverCol(null)
  }

  const items = useMemo<CardItem[]>(() => {
    const out: CardItem[] = []
    for (const uniId of user.likes) {
      const u = unis[uniId]
      if (!u) continue
      const progs = programsByUni[uniId] || []
      const future = progs
        .flatMap((p) => p.deadlines.map((d) => ({ d, days: daysUntil(d.date) })))
        .filter((x) => upcoming(x.d,x.days))
        .sort((a, b) => a.days - b.days)
      const near = future[0]
      let matsTotal = 0, matsChecked = 0
      for (const p of progs) {
        matsTotal += p.materials.length
        matsChecked += p.materials.filter(m => user.checklist[p.id]?.includes(m)).length
      }
      out.push({
        uniId, uniName: u.name.en, uniCountry: u.country,
        status: statusOf(uniId),
        programs: progs,
        days: near ? near.days : NaN,
        date: near ? near.d.date : null,
        beforeDate: near?.d.beforeDate,
        matsChecked, matsTotal,
        reqCount: progs.filter(hasRequirement).length,
      })
    }
    return out
  }, [user.likes, unis, programsByUni, user.checklist, user.status,today])

  const buckets = useMemo(() => {
    const m: Record<AppStatus, CardItem[]> = { pending: [], submitted: [], result: [], offer: [] }
    for (const it of items) m[it.status].push(it)
    for (const k of ORDER) {
      if (user.settings.sortBy === 'added') continue
      m[k].sort((a, b) => {
        if (user.settings.sortBy === 'name') return a.uniName.localeCompare(b.uniName)
        if (Number.isNaN(a.days) && Number.isNaN(b.days)) return a.uniName.localeCompare(b.uniName)
        if (Number.isNaN(a.days)) return 1
        if (Number.isNaN(b.days)) return -1
        return a.days - b.days
      })
    }
    return m
  }, [items,user.settings.sortBy])

  const saved = user.savedPrograms.map(id => byProgramId[id]).filter(p => p && typeof p.id === 'string')
  const active = [...new Map([...saved,...items.flatMap(x => x.programs)].map(p=>[p.id,p])).values()]
  const likedCount = items.length
  const materialsChecked = active.reduce((sum,p) => sum + p.materials.filter(m => user.checklist[p.id]?.includes(m)).length,0)
  const materialsTotal = active.reduce((sum,p) => sum + p.materials.length,0)
  const near = active.flatMap(p => p.deadlines.map(d => ({p,d,days:daysUntil(d.date)})))
    .filter(x=>upcoming(x.d,x.days) && x.days <= 7).sort((a,b) => a.days-b.days)
  const exportTable = () => {
    const table = [['院校','国家和地区','进度','项目','申请人','轮次','截止日期','距所列日期天数','要求','材料','已完成材料','官方入口','提交限制']]
    const row = (id: string, state: string, p?: Program) => {
      for (const d of p?.deadlines.length ? p.deadlines : [null]) {
        table.push([unis[id]?.name.en || id,unis[id]?.country || '',state,p?.program || '',d ? groupLabel(d) : '',d?.round || '',
          d?.date || '',d ? String(daysUntil(d.date)) : '',p ? requirementText(p):'',p?.materials.join(' / ') || '',
          p ? p.materials.filter(m=>user.checklist[p.id]?.includes(m)).join(' / ') : '',p?.sourceUrl || '',d?.beforeDate?'须在所列日期前提交':''])
      }
    }
    const exported = new Set<string>()
    for (const it of items) {
      const label = COLS.find(c => c.key === it.status)!.name
      if (!it.programs.length) row(it.uniId,label)
      for (const p of it.programs) {row(it.uniId,label,p);exported.add(p.id)}
    }
    for (const p of saved) if (!exported.has(p.id)) row(p.universityId,'收藏项目',p)
    download('rankingselect-board.csv','text/csv;charset=utf-8',csv(table))
  }

  return (
    <div className="wrap page">
      <div className="page-title"><h1>我的申请看板</h1><Link to="/compare">对比收藏</Link></div>
      <div className="actions summary">
        <Heart size={16}/> {likedCount} 所院校
        <Bookmark size={16}/> {saved.length} 个项目
        <CheckSquare size={16}/> 已备材料 {materialsChecked} / {materialsTotal}
        <CalendarClock size={16}/> 7 天内截止 {near.length} 轮
      </div>
      <BoardTools programs={active} exportTable={exportTable}/>
      {near.length > 0 && <details className="notice"><summary>未来 7 天的截止提醒 · {near.length} 轮</summary>
        {near.map(({p,d},i) => <p key={i}><Link to={'/program/'+p.id}>{d.date} · {unis[p.universityId]?.name.en} · {p.program} · {roundLabel(d)}</Link></p>)}
      </details>}
      {user.savedPrograms.length > 0 && <section className="shortlist">
        <div className="section-line"><h2>收藏的项目</h2><Link to="/compare?view=programs">对比项目</Link></div>
        {saved.map(p => <details key={p.id}><summary>{p.program} · {unis[p.universityId]?.name.en} · 材料 {p.materials.filter(m=>user.checklist[p.id]?.includes(m)).length}/{p.materials.length}</summary>
          <ProgramCard p={p}/></details>)}
        {saved.length < user.savedPrograms.length && <p>部分收藏项目已不在当前周期，备份仍保留其 ID 和进度。</p>}
      </section>}
      <div className="section-line"><h2>院校进度</h2>
        <select className="field" aria-label="看板排序" value={user.settings.sortBy}
          onChange={e=>setSettings({sortBy:e.target.value as typeof user.settings.sortBy})}>
          <option value="deadline">最近截止优先</option><option value="name">按院校名</option><option value="added">按收藏顺序</option>
        </select>
      </div>
      <section className="me-board">
        {ready && likedCount === 0 ? (
          <div className="empty">
            <Inbox size={26} style={{ marginBottom: 14, color: 'var(--ink-5)' }} />
            <p style={{ fontSize: 15, color: 'var(--ink-3)', marginBottom: 18 }}>
              还没有收藏的院校。去榜单里点亮一颗心，这里就会出现申请卡片。
            </p>
            <Link to="/ranking?src=qs" className="mbtn solid" data-cursor>
              前往榜单 <ArrowRight size={14} />
            </Link>
          </div>
        ) : (
          <div className="board">
            {COLS.map((col) => (
              <div className="col" key={col.key}>
                <div className="col-head">
                  <span className="col-dot" style={{ background: col.dot }} />
                  <span className="col-name">{col.name}</span>
                  <span className="col-count">{buckets[col.key].length}</span>
                </div>
                <div
                  className={`col-body${overCol === col.key ? ' drag-over' : ''}`}
                  onDragOver={(e) => { e.preventDefault(); setOverCol(col.key) }}
                  onDragLeave={(e) => {
                    if (!(e.relatedTarget instanceof Node) || !e.currentTarget.contains(e.relatedTarget)) setOverCol(null)
                  }}
                  onDrop={(e) => { e.preventDefault(); handleDrop(col.key) }}
                >
                  {buckets[col.key].map((it) => {
                    const tone = toneFor(it.days)
                    const prog0 = it.programs.find(p=>p.deadlines.some(d=>d.date===it.date)) || it.programs[0]
                    const hasProg = it.programs.length > 0
                    const idx = ORDER.indexOf(it.status)
                    const next = idx < ORDER.length - 1 ? ORDER[idx + 1] : null
                    return (
                      <div
                        className={`kcard${dragId === it.uniId ? ' dragging' : ''}`}
                        key={it.uniId}
                        data-cursor
                        draggable
                        onDragStart={(e) => {
                          setDragId(it.uniId)
                          e.dataTransfer.effectAllowed = 'move'
                          e.dataTransfer.setData('text/plain', it.uniId)
                        }}
                        onDragEnd={() => { setDragId(null); setOverCol(null) }}
                        onClick={() => open(it.uniId)}
                      >
                        <div className="kcard-top">
                          <div className="kcard-uni">
                            <button className="link" onClick={e => { e.stopPropagation(); open(it.uniId) }}>{it.uniName}</button>
                            <small>{it.uniCountry}</small>
                          </div>
                          {hasProg && it.programs.some((p) => p.verified) && <span className="badge ok">已校对</span>}
                        </div>

                        <div className="kcard-prog">
                          {hasProg ? (prog0.program + (it.programs.length > 1 ? ` 等 ${it.programs.length} 个项目` : '')) : '暂无项目情报'}
                        </div>

                        <div className="kcard-foot">
                          {it.date && <span className="num">{it.date}{it.beforeDate && ' 前'}</span>}
                          {!Number.isNaN(it.days) && <span className={`cd ${tone}`}>{countdownLabel(it.days,it.beforeDate)}</span>}
                        </div>

                        <div className="kcard-mats">
                          {it.matsTotal > 0 && <span>材料 {it.matsChecked}/{it.matsTotal}</span>}
                          <span>{it.reqCount > 0 ? `要求已抽取 ${it.reqCount}` : '暂无要求情报'}</span>
                        </div>

                        <div className="kcard-status" onClick={(ev) => ev.stopPropagation()}>
                          <select
                            className="field status-sel" aria-label={it.uniName + " 进度"}
                            value={it.status}
                            data-cursor
                            onChange={(e) => setStatus(it.uniId, e.target.value as AppStatus)}
                          >
                            {STATUS_OPT.map((o) => <option key={o.v} value={o.v}>{o.label}</option>)}
                          </select>
                          {next && (
                            <button
                              className="status-next"
                              data-cursor
                              title={'移到「' + (STATUS_OPT.find((o) => o.v === next)!.label) + '」'}
                              onClick={() => setStatus(it.uniId, next)}
                            >
                              <ChevronRight size={14} />
                            </button>
                          )}
                        </div>

                        <div className="kcard-grip" aria-hidden="true"><GripVertical size={12} /></div>
                      </div>
                    )
                  })}
                  {buckets[col.key].length === 0 && <div className="col-empty">拖到这里</div>}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <div style={{ padding: '20px 0 60px' }}>
        <Link to="/ranking?src=qs" className="mbtn" data-cursor>
          继续在榜单里寻找 <ArrowRight size={14} />
        </Link>
      </div>
    </div>
  )
}
