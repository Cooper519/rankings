import { useMemo, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import {
  CheckCircle2,
  Clock3,
  ExternalLink,
  FileCheck2,
  GraduationCap,
  Heart,
  Link2,
  Search,
  SlidersHorizontal,
} from 'lucide-react'
import { rankingEdition, useData } from '../hooks/useData'
import { fold, matches } from '../data/search'
import { hasRequirement } from '../components/ProgramCard'
import type { Program, RankingSource } from '../types'
import { RANKING_SOURCES } from '../types'
import LikeButton from '../components/LikeButton'
import { useDrawer } from '../store/drawer'
import { isLiked, useUser } from '../store/likes'

const SRC_LABEL: Record<RankingSource, string> = {
  qs: 'QS', the: 'THE', arwu: 'ARWU', usnews: 'U.S. News', csrankings: 'CS Rankings',
}

type CoverageFilter = 'all' | 'incomplete' | 'covered' | 'missing' | 'outside'

function programStats(programs: Program[]) {
  return {
    total: programs.length,
    verified: programs.filter((p) => p.verified).length,
    deadlines: programs.reduce((sum, p) => sum + p.deadlines.length, 0),
    requirements: programs.filter(hasRequirement).length,
  }
}

function urlLabel(value: string): string {
  try {
    const url = new URL(value)
    const host = url.hostname.replace(/^www\./, '')
    return url.pathname === '/' || !url.pathname ? host : `${host}/...`
  } catch {
    return value
  }
}

export default function Ranking() {
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const { open } = useDrawer()
  useUser()
  const src = RANKING_SOURCES.find(key => key === params.get('src')) || 'qs'
  const setSrc = (s: RankingSource) => {
    const next = new URLSearchParams(params)
    next.set('src', s)
    setLimit(100)
    setParams(next, { replace: true })
  }

  const q = params.get('q') || ''
  const setQ = (v: string) => {
    const next = new URLSearchParams(params)
    if (v) next.set('q',v)
    else next.delete('q')
    setParams(next,{replace:true})
  }
  const [region, setRegion] = useState('')
  const [onlyEuro, setOnlyEuro] = useState(false)
  const [onlyPrograms, setOnlyPrograms] = useState(false)
  const [onlyRequirements, setOnlyRequirements] = useState(false)
  const [subject, setSubject] = useState('')
  const [coverageFilter, setCoverageFilter] = useState<CoverageFilter>('all')
  const [limit, setLimit] = useState(100)

  const data = useData()
  const {
    rankings,
    index,
    unis,
    europeIds,
    programsByUni,
    canonicalById,
    feature2CoverageByUni,
    schoolUrlByUni,
    ready, schoolSearch, programSearch, dataManifest,
  } = data
  const entries = rankings[src] || []
  const europeSet = useMemo(() => new Set(europeIds), [europeIds])

  const subjects = useMemo(() => {
    const s = new Set<string>()
    // 跨榜切换时保留已选学科，即使下一榜暂时没有匹配项。
    if (subject) s.add(subject)
    entries.forEach((e) => {
      for (const p of programsByUni[e.universityId] || []) {
        if (p.subject && p.subject !== 'General') s.add(p.subject)
      }
    })
    return Array.from(s).sort()
  }, [entries, programsByUni, subject])

  const regions = useMemo(() => {
    const s = new Set<string>()
    if (region) s.add(region)
    entries.forEach((e) => {
      const u = unis[e.universityId]
      s.add(u?.region || e.country || '-')
    })
    return Array.from(s).sort()
  }, [entries, unis, region])

  const filtered = useMemo(() => {
    const ql = fold(q)
    return entries.filter((e) => {
      const u = unis[e.universityId]
      const reg = u?.region || e.country || '-'
      const canonicalId = canonicalById[e.universityId] || e.universityId
      const progs = programsByUni[e.universityId] || programsByUni[canonicalId] || []
      const stats = programStats(progs)
      const coverage = feature2CoverageByUni[e.universityId] || feature2CoverageByUni[canonicalId]
      const isCovered = coverage?.coverageStatus === 'covered' && coverage.urlCount > 0
      const isMissing = coverage?.coverageStatus === 'missing'
      const isOutside = !coverage
      if (onlyEuro && !europeSet.has(canonicalId)) return false
      if (onlyPrograms && stats.total === 0) return false
      if (onlyRequirements && stats.requirements === 0) return false
      if (coverageFilter === 'covered' && !isCovered) return false
      if (coverageFilter === 'missing' && !isMissing) return false
      if (coverageFilter === 'outside' && !isOutside) return false
      if (coverageFilter === 'incomplete' && isCovered) return false
      if (region && reg !== region) return false
      // 学科、申请要求、项目关键词必须落在同一项目上，不能跨项目拼出命中。
      const bySchool = matches(schoolSearch[canonicalId],ql)
      if (!subject && !onlyRequirements && bySchool) return true
      return progs.some(p => (!subject || p.subject === subject) &&
        (!onlyRequirements || hasRequirement(p)) && (bySchool || matches(programSearch[p.id],ql)))
    })
  }, [
    entries, schoolSearch, programSearch,
    unis,
    q,
    region,
    onlyEuro,
    onlyPrograms,
    onlyRequirements,
    coverageFilter,
    subject,
    europeSet,
    programsByUni,
    canonicalById,
    feature2CoverageByUni,
  ])

  const visible = src === 'csrankings' ? filtered : filtered.slice(0, limit)

  return (
    <div className="wrap" style={{ paddingTop: 'calc(var(--nav-h) + 50px)' }}>
      <div>
        <div className="sec-head" style={{ marginBottom: 30 }}>
          <div className="l">
            <h1>大学排名</h1>
          </div>
          <p className="note">
            {SRC_LABEL[src]} {rankingEdition(src, entries)} · {ready ? filtered.length : '-'} 所 · 学科按官方分类或项目名称归类。
          </p>
        </div>
      </div>

      {dataManifest.rankingRefresh?.sources[src]?.fallback && <p role="status" className="notice">本次未能刷新 {SRC_LABEL[src]}，当前显示上次有效快照。</p>}
      <div>
        <div className="tabs">
          {RANKING_SOURCES.map((s) => (
            <button
              key={s}
              className={`tab${s === src ? ' active' : ''}`}
              aria-pressed={s === src}
              aria-label={SRC_LABEL[s]+' '+rankingEdition(s, rankings[s])}
              data-cursor
              onClick={() => setSrc(s)}
            >
              {s === 'csrankings' ? <>CS<span className="cs-long"> Rankings</span></> : SRC_LABEL[s]}
              <span className="yr">{rankingEdition(s, rankings[s])}</span>
            </button>
          ))}
        </div>
      </div>

      <div>
        <div className="toolbar rank-tools">
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <Search size={14} style={{ position: 'absolute', left: 12, color: 'var(--ink-4)', pointerEvents: 'none' }} />
            <input
              className="field"
              placeholder="院校、国家或专业" aria-label="搜索榜单"
              value={q}
              onChange={(e) => setQ(e.target.value)}
              style={{ paddingLeft: 34, minWidth: 220 }}
            />
          </div>
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <SlidersHorizontal size={13} style={{ position: 'absolute', left: 12, color: 'var(--ink-4)', pointerEvents: 'none' }} />
            <select className="field" aria-label="地区" value={region} onChange={(e) => setRegion(e.target.value)} style={{ paddingLeft: 34, paddingRight: 30 }}>
              <option value="">全部地区</option>
              {regions.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </div>
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <GraduationCap size={13} style={{ position: 'absolute', left: 12, color: 'var(--ink-4)', pointerEvents: 'none' }} />
            <select className="field" aria-label="学科" value={subject} onChange={(e) => setSubject(e.target.value)} style={{ paddingLeft: 34, paddingRight: 30 }}>
              <option value="">全部学科</option>
              {subjects.map((sb) => <option key={sb} value={sb}>{sb}</option>)}
            </select>
          </div>
          <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
            <Link2 size={13} style={{ position: 'absolute', left: 12, color: 'var(--ink-4)', pointerEvents: 'none' }} />
            <select
              className="field"
              aria-label="官方硕士目录覆盖筛选"
              value={coverageFilter}
              onChange={(e) => { setCoverageFilter(e.target.value as CoverageFilter); setLimit(100) }}
              style={{ paddingLeft: 34, paddingRight: 30 }}
            >
              <option value="all">全部目录状态</option>
              <option value="incomplete">待补或范围外</option>
              <option value="covered">已有官方目录</option>
              <option value="missing">待补官方目录</option>
              <option value="outside">当前范围外</option>
            </select>
          </div>
          <button aria-pressed={onlyEuro} className={`mbtn${onlyEuro ? ' solid' : ''}`} onClick={() => setOnlyEuro((v) => !v)}>
            <Heart size={13} fill={onlyEuro ? 'currentColor' : 'none'} /> 欧洲目标
          </button>
          <button aria-pressed={onlyPrograms} className={`mbtn${onlyPrograms ? ' solid' : ''}`} onClick={() => setOnlyPrograms((v) => !v)}>
            <GraduationCap size={13} /> 有项目
          </button>
          <button aria-pressed={onlyRequirements} className={`mbtn${onlyRequirements ? ' solid' : ''}`} onClick={() => setOnlyRequirements((v) => !v)}>
            <FileCheck2 size={13} /> 有要求
          </button>
          <div className="spacer" />
          <span className="meta-line">{ready ? filtered.length : '-'} 所 · 显示 {visible.length}</span>
        </div>
      </div>

      {ready && !filtered.length && <p className="notice">暂无匹配院校，请更改榜单或筛选条件。</p>}
      {!ready ? (
        <p className="empty">加载中...</p>
      ) : (
        <div className="ledger-scroll" role="region" aria-label="大学排名表" tabIndex={0}>
          <table className="ledger">
          <thead>
            <tr>
              <th>#</th>
              <th>院校</th>
              <th>国家 / 地区</th>
              <th>项目与要求</th>
              <th>官方硕士目录</th>
              <th>跨榜排位</th>
              <th className="c"></th>
            </tr>
          </thead>
          <tbody>
            {visible.map((e) => {
              const u = unis[e.universityId]
              const name = u?.name?.en || e.name
              const entry = index.byId[e.universityId]
              const liked = isLiked(e.universityId)
              const canonicalId = canonicalById[e.universityId] || e.universityId
              const stats = programStats(programsByUni[e.universityId] || programsByUni[canonicalId] || [])
              const coverage = feature2CoverageByUni[e.universityId] || feature2CoverageByUni[canonicalId]
              const isCovered = coverage?.coverageStatus === 'covered' && coverage.urlCount > 0
              const isMissing = coverage?.coverageStatus === 'missing'
              const officialUrl = isCovered ? coverage.urls[0] : undefined
              const schoolUrl = schoolUrlByUni[e.universityId] || schoolUrlByUni[canonicalId]
              const secondaryUrl = schoolUrl?.url !== officialUrl ? schoolUrl?.url : undefined
              return (
                <tr key={e.universityId}
                  className={`uni-row${liked ? ' liked' : ''}`}
                  onClick={() => open(canonicalId)}>
                  <td className="rank-no num">{e.rank}</td>
                  <td className="uni-cell">
                    <button className="uni-name" onClick={event => {event.stopPropagation(); open(canonicalId)}}>{name}</button>
                    <div className="uni-sub"><span className="flag">{e.country}</span></div>
                  </td>
                  <td><span className="flag">{u?.region || e.country || '-'}</span></td>
                  <td>
                    <div className="program-mini">
                      <span><b>{stats.total}</b> 项目</span>
                      <span><b>{stats.deadlines}</b> 截止日期</span>
                      <span><b>{stats.requirements}</b> 有要求</span>
                      {stats.verified > 0 && <span className="ok"><b>{stats.verified}</b> 已校对</span>}
                    </div>
                  </td>

                  <td>
                    <div className="coverage-mini">
                      <span className={isCovered ? 'covered' : isMissing ? 'missing' : 'outside'}>
                        {isCovered ? <CheckCircle2 size={13} /> : isMissing ? <Clock3 size={13} /> : <Link2 size={13} />}
                        {isCovered ? `${coverage.urlCount} 个 URL` : isMissing ? '待补' : '范围外'}
                      </span>
                      {officialUrl && (
                        <a
                          className="directory-url"
                          href={officialUrl}
                          target="_blank"
                          rel="noreferrer"
                          title="打开首个官方硕士项目或目录 URL"
                          aria-label={`打开 ${name} 的首个官方硕士目录`}
                          onClick={(ev) => ev.stopPropagation()}
                        >
                          目录 URL <ExternalLink size={12} />
                        </a>
                      )}
                      {secondaryUrl && (
                        <a
                          className="school-url"
                          href={secondaryUrl}
                          target="_blank"
                          rel="noreferrer"
                          title={`${schoolUrl.urlKind === 'school-homepage' ? '学校官网' : '学校官方入口'}：${secondaryUrl}`}
                          aria-label={`打开 ${name} 的学校 URL`}
                          onClick={(ev) => ev.stopPropagation()}
                        >
                          {urlLabel(secondaryUrl)} <ExternalLink size={12} />
                        </a>
                      )}
                      {!officialUrl && !secondaryUrl && <span className="url-missing">URL 待补</span>}
                    </div>
                  </td>

                  <td>
                    <div className="cross-mini">
                      {RANKING_SOURCES.filter((s) => s !== src).map((s) => {
                        const r = entry?.ranks.find((x) => x.source === s)
                        return (
                          <span key={s} className={r && r.rank <= 20 ? 'hi' : ''}>
                            {SRC_LABEL[s]} <b>{r ? r.rank : '-'}</b>
                          </span>
                        )
                      })}
                    </div>
                  </td>
                  <td className="c" onClick={(ev) => ev.stopPropagation()}>
                    <LikeButton universityId={e.universityId} size={28} />
                  </td>
                </tr>
              )
            })}
          </tbody>
          </table>
        </div>
      )}

      {ready && src !== 'csrankings' && filtered.length > visible.length && (
        <div style={{ textAlign: 'center', marginTop: 30 }}>
          <button className="mbtn" data-cursor onClick={() => setLimit((l) => l + 100)}>
            再展开 100 所
          </button>
        </div>
      )}

      <div style={{ display: 'flex', gap: 12, marginTop: 40, flexWrap: 'wrap' }}>
        <button className="mbtn" data-cursor onClick={() => navigate('/me')}>前往申请看板</button>
        <button className="mbtn" data-cursor onClick={() => navigate('/')}>回到首页</button>
      </div>
    </div>
  )
}
