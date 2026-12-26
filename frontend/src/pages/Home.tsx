import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowDown, ArrowUpRight, CalendarDays, Search } from 'lucide-react'
import { rankingEdition, useData } from '../hooks/useData'
import { useUser } from '../store/likes'
import { RANKING_SOURCES, type RankingSource } from '../types'
import { fold, matches } from '../data/search'
import { countdownLabel, daysUntil, groupLabel, nextDate } from '../utils/countdown'
import LikeButton from '../components/LikeButton'
import { useDrawer } from '../store/drawer'

const labels: Record<RankingSource, string> = { qs:'QS', the:'THE', arwu:'ARWU', usnews:'U.S. News', csrankings:'CS' }
const titles: Record<RankingSource, string> = {qs:'QS World University Rankings',the:'Times Higher Education',arwu:'Academic Ranking of World Universities',usnews:'U.S. News Best Global Universities',csrankings:'CS Rankings'}

export default function Home() {
  const {rankings,rankedIds,index,unis,europeIds,uniquePrograms,schoolSearch,programSearch,canonicalById,dataManifest,today} = useData()
  const {open} = useDrawer()
  const {likes} = useUser()
  const [params,setParams] = useSearchParams()
  const query = params.get('q') || ''
  const [scope,setScope] = useState('global')
  const [sort,setSort] = useState<RankingSource>('qs')
  const [limit,setLimit] = useState(12)
  const needle = fold(query)
  const universities = useMemo(() => {
    const list = scope === 'europe' ? europeIds : scope === 'likes' ? likes : [...rankedIds]
    const ids = needle && scope === 'global' ? Object.keys(index.byId).filter(id => index.byId[id].id === id) : list
    return ids.filter(id => index.byId[id] && matches(schoolSearch[id], needle))
      .map(id => ({id, ranks: Object.fromEntries(index.byId[id].ranks.map(r => [r.source,r.rank]))}))
      .sort((a,b) => (a.ranks[sort] ?? Infinity) - (b.ranks[sort] ?? Infinity) ||
        unis[a.id].name.en.localeCompare(unis[b.id].name.en))
  },[scope,sort,needle,likes,rankedIds,europeIds,index,schoolSearch,unis])

  const projects = useMemo(() => {
    const list = uniquePrograms.filter(p => matches(programSearch[p.id],needle))
      .map(p => ({p,deadline: nextDate(p)})).filter(row => needle || row.deadline)
    list.sort((a,b) => (a.deadline?.date || 'z').localeCompare(b.deadline?.date || 'z') || b.p.materials.length-a.p.materials.length)
    if (needle) return list
    // 首页展示不同学校的最近轮次，其余同日项目在项目库中查看。
    const seen = new Set<string>()
    return list.filter(({p}) => {
      const id = canonicalById[p.universityId] || p.universityId
      if (seen.has(id)) return false
      seen.add(id)
      return true
    })
  },[uniquePrograms,needle,programSearch,canonicalById,today])

  const projectLink = needle ? '/programs?q='+encodeURIComponent(query) : '/programs?upcoming=1&sort=date'
  const search = (value: string) => {
    setParams(value ? {q:value} : {},{replace:true})
    setLimit(12)
    setScope('global')
  }
  return <div className="wrap explorer">
    <section className="explore-head">
      <h1 className="ts-title">查院校，选硕士项目</h1>
      <form role="search" onSubmit={e => {
        e.preventDefault()
        document.getElementById(universities.length ? 'schools' : 'project-hits')?.focus()
      }}>
        <Search size={21} aria-hidden="true"/>
        <input type="search" aria-label="搜索院校或硕士项目" placeholder="输入院校、简称、国家或专业" value={query} onChange={e => search(e.target.value)}/>
        <button type="submit" className="mbtn solid">搜索</button>
      </form>
      <div className="suggestions">{needle ? <>
        <span>{universities.length.toLocaleString()} 所院校</span>
        <Link className="link" to={projectLink}>查看 {projects.length.toLocaleString()} 个匹配项目 <ArrowUpRight size={14}/></Link>
      </> : <>试试
        {['慕尼黑工业大学','KTH','Computer Science','Data Science'].map(word => <button key={word} onClick={() => search(word)}>{word}</button>)}
      </>}
      </div>
    </section>
    <div className={'explore-layout'+(needle && projects.length && !universities.length ? ' project-first' : '')}>
      <section className="directory">
        <div className="section-line">
          <h2 id="schools" tabIndex={-1}>{needle ? '院校结果' : '跨榜选校'} <small>{universities.length.toLocaleString()} 所</small></h2>
          <div className="segmented">{Object.entries({global:'全部',europe:'欧洲目标',likes:'已收藏'}).map(([key,title]) =>
            <button key={key} aria-pressed={scope === key} onClick={() => {setScope(key);setLimit(12)}}>{title}</button>)}</div>
        </div>
        {universities.length > 0 && <div className="matrix" role="region" tabIndex={0} aria-label="五榜院校排名，可横向滚动">
          <table><thead><tr><th scope="col">院校 / 国家和地区</th>
            {RANKING_SOURCES.map(s => <th key={s} scope="col" aria-sort={s===sort?'ascending':'none'}>
              <button className={s===sort?'sorted':''} title={'按 '+titles[s]+' 排序'} onClick={() => setSort(s)}>
                {labels[s]}{s===sort && <ArrowDown size={13}/>}<small>{rankingEdition(s,rankings[s])}</small>
              </button></th>)}<th scope="col">收藏</th>
          </tr></thead>
          <tbody>{universities.slice(0,limit).map(({id,ranks}) => <tr key={id}>
            <th scope="row"><button className="school-name" onClick={() => open(id)}>{unis[id].name.en}<small>{unis[id].country}</small></button></th>
            {RANKING_SOURCES.map(s => <td key={s} className={s===sort?'sorted':''}>{ranks[s] ?? <span className="subtle">—</span>}</td>)}
            <td><LikeButton universityId={id}/></td>
          </tr>)}</tbody></table>
        </div>}
        {!universities.length && <p className="empty">{scope === 'likes' ? '点击学校旁的爱心即可收藏。' : '没有匹配的院校，请查看项目结果或更换关键词。'}</p>}
        <div className="section-line footline">
          {universities.length > limit && <button className="link" onClick={() => setLimit(limit+25)}>显示更多院校</button>}
          <Link to={'/ranking?src='+sort}>查看 {labels[sort]} 榜单与筛选 <ArrowUpRight size={15}/></Link>
        </div>
      </section>
      <aside className="upcoming">
        <div className="section-line"><h2 id="project-hits" tabIndex={-1}>{needle ? '硕士项目' : '近期截止'} {needle && <small>{projects.length} 个</small>}</h2>
          <CalendarDays size={20} aria-hidden="true"/></div>
        {projects.slice(0,5).map(({p,deadline}) => <Link key={p.id} className="agenda" to={'/program/'+p.id}>
          {deadline && <div><time dateTime={deadline.date}>{deadline.date}{deadline.beforeDate && ' 前'}</time><span>{countdownLabel(daysUntil(deadline.date),deadline.beforeDate)}</span></div>}
          <strong>{p.program}</strong>
          <small>{unis[p.universityId]?.name.en}</small>
          {deadline && deadline.applicantGroup !== 'All' && <small>{groupLabel(deadline)}{p.deadlines.length>1 && ' · 另有其他轮次或人群'}</small>}
        </Link>)}
        {!projects.length && <p className="subtle">{needle ? '未找到项目，请尝试英文项目名。' : '暂时没有已知的后续截止日。'}</p>}
        <Link className="link" to={projectLink}>{needle ? '在项目库中筛选' : '查看全部待截止项目'}</Link>
        <p className="subtle">日期按已收录轮次显示，请核对适用人群与校方通知。</p>
      </aside>
    </div>
    <footer className="explorer-foot">
      <div className="actions">{RANKING_SOURCES.map(s => <Link key={s} to={'/ranking?src='+s} title={titles[s]}>{s==='csrankings'?'CS Rankings':labels[s]} {rankingEdition(s,rankings[s])}</Link>)}</div>
      <p>— 表示当前快照未收录。数据更新于 {dataManifest.dataTimestamp.slice(0,10)} · <Link to="/data-status">查看数据来源与覆盖情况</Link></p>
    </footer>
  </div>
}
