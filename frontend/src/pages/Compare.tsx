import { useMemo, useState } from 'react'
import { ArrowRight, Download, ExternalLink, GitCompareArrows } from 'lucide-react'
import { Link, useSearchParams } from 'react-router-dom'
import { groupLabel, roundLabel } from '../utils/countdown'
import { feeText, hasRequirement, requirementText, timing } from '../components/ProgramCard'
import { download, csv } from '../utils/export'
import { useData } from '../hooks/useData'
import { useUser } from '../store/likes'
import type { Program, RankingSource } from '../types'
import { RANKING_SOURCES } from '../types'

const SOURCE_LABEL: Record<RankingSource, string> = {
  qs: 'QS',
  the: 'THE',
  arwu: 'ARWU',
  usnews: 'US News',
  csrankings: 'CS Rankings',
}

/** 相同投递事件的多份证据在详情中保留，在对比表中只显示一次。 */
function datesFor(program: Program, events: string[]) {
  const rows = program.timeline?.filter(t => events.includes(t.event) && t.verificationStatus !== 'rejected')
    .map(t => [roundLabel(t), timing(t)].filter(Boolean).join(' '))
  return [...new Set(rows)].join('；')
}

function downloadCsv(rows: CompareItem[]) {
  const header = [
    '院校', '国家', ...RANKING_SOURCES.map((source) => SOURCE_LABEL[source]),
    '项目数', '有截止日期项目', '有要求项目', '已校对项目', '学科', '官网',
  ]
  const body = rows.map((item) => [
    item.name,
    item.country,
    ...RANKING_SOURCES.map((source) => item.ranks[source] ?? ''),
    item.programs.length,
    item.deadlinePrograms,
    item.requirementPrograms,
    item.verifiedPrograms,
    item.subjects.join(' / '),
    item.website,
  ])
  download('rankingselect-university-comparison.csv','text/csv;charset=utf-8',csv([header,...body]))
}

interface CompareItem {
  id: string
  name: string
  country: string
  website: string
  programs: Program[]
  ranks: Partial<Record<RankingSource, number>>
  deadlinePrograms: number
  requirementPrograms: number
  verifiedPrograms: number
  subjects: string[]
}

export default function Compare() {
  const [params,setParams] = useSearchParams()
  const [excluded,setExcluded] = useState<string[]>([])
  const { unis, index, programsByUni, canonicalById, ready, byProgramId } = useData()
  const user = useUser()

  const items = useMemo<CompareItem[]>(() => {
    const seen = new Set<string>()
    const result: CompareItem[] = []
    for (const likedId of user.likes) {
      const id = canonicalById[likedId] || likedId
      if (excluded.includes(id) || seen.has(id)) continue
      seen.add(id)
      const university = unis[id] || unis[likedId]
      if (!university) continue
      const programs = programsByUni[likedId] || programsByUni[id] || []
      const entry = index.byId[likedId] || index.byId[id]
      result.push({
        id,
        name: university.name.en,
        country: university.country,
        website: university.website,
        programs,
        ranks: Object.fromEntries((entry?.ranks || []).map((rank) => [rank.source, rank.rank])),
        deadlinePrograms: programs.filter((program) => program.deadlines.length > 0).length,
        requirementPrograms: programs.filter(hasRequirement).length,
        verifiedPrograms: programs.filter((program) => program.verified).length,
        subjects: Array.from(new Set(programs.map((program) => program.subject).filter((subject) => subject && subject !== 'General'))).sort(),
      })
      if (result.length === 4) break
    }
    return result
  }, [canonicalById, index.byId, programsByUni, unis, user.likes, excluded])

  const comparePrograms = params.get('view') === 'programs'
  const options = comparePrograms ? user.savedPrograms.filter(id => byProgramId[id]?.program) : user.likes.filter(id => unis[id]?.name)
  const selected = options.filter(id=>!excluded.includes(id)).slice(0,4)
  const choices = selected.map(id => byProgramId[id])
  const rows: [string, (p:Program)=>string][] = [
    ['院校',p=>unis[p.universityId]?.name.en],
    ['申请周期',p=>p.cycleId || '待确认'],
    ['学科',p=>p.subject === 'General' ? '待分类' : p.subject+(p.subjectInferred?'（按名称）':'')],
    ['开放申请',p=>p.applicationWindows?.map(t=>[groupLabel(t),t.date].join(' ')).join('；') || '待确认'],
    ['申请截止',p=>datesFor(p,['deadline','application_deadline']) || p.deadlines.map(d=>[roundLabel(d),d.date].join(' ')).join('；')],
    ['补件截止',p=>datesFor(p,['document_deadline','documents_deadline']) || '待确认'],
    ['申请要求',requirementText],
    ['适用条件',p=>p.requirementNotes || '请核对官网'],
    ['学费与注册费',feeText],
    ['材料',p=>p.materials.join('、')],
    ['核验',p=>p.verified?'已核验':'待核对'],
    ['官方入口',p=>p.sourceUrl],
  ]
  return (
    <div className="wrap page">
      <div className="page-title"><h1>收藏对比</h1>
        <div className="segmented">{['院校','项目'].map((label,i)=>
          <button key={label} aria-pressed={comparePrograms===!!i} onClick={()=>{setParams(i?{view:'programs'}:{});setExcluded([])}}>{label}</button>)}</div>
      </div>
      {!!options.length && <details className="selector"><summary>选择对比对象 · {selected.length} / 4</summary>
        {options.map(id=><label key={id}><input type="checkbox" checked={selected.includes(id)} disabled={selected.length>=4 && !selected.includes(id)}
          onChange={()=>setExcluded(options.filter(other=>other===id ? selected.includes(id) : !selected.includes(other)))}/>
          {comparePrograms ? byProgramId[id].program+' · '+unis[byProgramId[id].universityId].name.en : unis[id].name.en}</label>)}
      </details>}
      {comparePrograms ? choices.length ? <>
        <button className="mbtn" onClick={()=>download('rankingselect-programs.csv','text/csv;charset=utf-8',
          csv([['项目',...choices.map(p=>p.program)],...rows.map(([label,get])=>[label,...choices.map(get)])]))}>导出项目 CSV</button>
        <div className="compare-scroll" tabIndex={0}><table className="compare-table">
          <thead><tr><th>项目</th>{choices.map(p=><th key={p.id}><Link to={'/program/'+p.id}>{p.program}</Link></th>)}</tr></thead>
          <tbody>{rows.map(([label,get])=><tr key={label}><th scope="row">{label}</th>
            {choices.map(p=><td key={p.id}>{label==='官方入口' && get(p) ? <a className="src-link" href={get(p)} target="_blank" rel="noreferrer">核对官网</a> : get(p) || '待确认'}</td>)}</tr>)}</tbody>
        </table></div>
      </> : <div className="empty">请先选择收藏项目。<Link className="link" to="/programs">前往项目库</Link></div> :
      !ready ? (
        <div className="empty">加载中...</div>
      ) : items.length === 0 ? (
        <div className="empty compare-empty">
          <GitCompareArrows size={28} />
          <p>还没有可对比的院校。先在榜单或院校详情中收藏 2–4 所学校。</p>
          <Link to="/ranking?src=qs" className="mbtn solid" data-cursor>
            前往榜单 <ArrowRight size={14} />
          </Link>
        </div>
      ) : (
        <>
          <div className="toolbar compare-toolbar">
            <span className="pill">当前 {items.length} / 4 所</span>
            {user.likes.length > 4 && <span className="meta-line">上方可更换对比院校</span>}
            <button className="mbtn" data-cursor onClick={() => downloadCsv(items)}>
              <Download size={13} /> 导出对比 CSV
            </button>
          </div>
          <div>
            <div className="compare-scroll">
              <table className="compare-table">
                <thead>
                  <tr>
                    <th>指标</th>
                    {items.map((item) => (
                      <th key={item.id}>
                        <Link to={`/university/${item.id}`} data-cursor>{item.name}</Link>
                        <small>{item.country}</small>
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {RANKING_SOURCES.map((source) => (
                    <tr key={source}>
                      <th>{SOURCE_LABEL[source]}</th>
                      {items.map((item) => <td className="num" key={item.id}>{item.ranks[source] ? `#${item.ranks[source]}` : '当前快照未收录'}</td>)}
                    </tr>
                  ))}
                  <tr>
                    <th>硕士项目</th>
                    {items.map((item) => <td className="num" key={item.id}>{item.programs.length}</td>)}
                  </tr>
                  <tr>
                    <th>含截止日期</th>
                    {items.map((item) => <td className="num" key={item.id}>{item.deadlinePrograms}</td>)}
                  </tr>
                  <tr>
                    <th>含申请要求</th>
                    {items.map((item) => <td className="num" key={item.id}>{item.requirementPrograms}</td>)}
                  </tr>
                  <tr>
                    <th>人工校对</th>
                    {items.map((item) => <td className="num" key={item.id}>{item.verifiedPrograms}</td>)}
                  </tr>
                  <tr>
                    <th>已收录学科</th>
                    {items.map((item) => <td key={item.id}>{item.subjects.length ? item.subjects.slice(0, 6).join('、') : '待分类'}</td>)}
                  </tr>
                  <tr>
                    <th>官方入口</th>
                    {items.map((item) => (
                      <td key={item.id}>
                        {item.website ? (
                          <a href={item.website} target="_blank" rel="noreferrer" className="src-link" data-cursor>
                            官网 <ExternalLink size={12} />
                          </a>
                        ) : 'URL 待补'}
                      </td>
                    ))}
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
