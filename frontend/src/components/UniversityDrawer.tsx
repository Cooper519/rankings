import { useLayoutEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import { ArrowUpRight, X, ExternalLink, FileText } from 'lucide-react'
import type { Program, RankingSource } from '../types'
import { RANKING_SOURCES } from '../types'
import { useData } from '../hooks/useData'
import LikeButton from './LikeButton'
import ProgramCard, { hasRequirement } from './ProgramCard'

const SRC_LABEL: Record<RankingSource, string> = {
  qs: 'QS', the: 'THE', arwu: 'ARWU', usnews: 'USNews', csrankings: 'CS',
}


export default function UniversityDrawer({
  universityId, onClose,
}: { universityId: string | null; onClose: () => void }) {
  const data = useData()
  const { unis, index, programsByUni, coverageByUni, feature2CoverageByUni, canonicalById } = data
  const uni = universityId ? (unis[canonicalById[universityId]] || unis[universityId]) : null
  const entry = universityId ? (index.byId[canonicalById[universityId]] || index.byId[universityId]) : undefined
  const rawProgs: Program[] = (universityId && programsByUni[universityId]) || []
  const coverage = universityId ? coverageByUni[universityId] : undefined
  const feature2Coverage = universityId
    ? (feature2CoverageByUni[universityId] || feature2CoverageByUni[canonicalById[universityId]])
    : undefined
  const officialUrls = feature2Coverage?.urls || []
  const progs = rawProgs.slice().sort((a, b) => {
    if (a.verified !== b.verified) return a.verified ? -1 : 1
    if (hasRequirement(a) !== hasRequirement(b)) return hasRequirement(a) ? -1 : 1
    return a.program.localeCompare(b.program)
  })

  const panel = useRef<HTMLDialogElement>(null)
  useLayoutEffect(() => {
    const node = panel.current
    if (!node || !uni) return
    const trigger = document.activeElement
    node.showModal()
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      node.close()
      document.body.style.overflow = overflow
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus({preventScroll:true})
    }
  },[uni])

  if (!uni) return null
  return (
    <dialog ref={panel} aria-label={uni.name.en} className="drawer"
      onCancel={onClose} onClick={e => {
        if (e.target === panel.current && e.clientX < e.currentTarget.getBoundingClientRect().left) onClose()
      }}>
            <div className="drawer-head">
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <button className="drawer-close" onClick={onClose} data-cursor>
                  <X size={14} /> 关闭
                </button>
                <LikeButton universityId={uni.id} />
                <Link to={`/university/${canonicalById[universityId!] || universityId}`} className="mbtn" style={{ padding: '6px 14px', fontSize: 11 }} data-cursor>
                  完整院校页 <ArrowUpRight size={12} />
                </Link>
              </div>
              <h3>{uni.name.en}</h3>
              <div className="d-meta">
                <span className="flag">{uni.country} · {uni.region}</span>
                {uni.website && (
                  <a href={uni.website} target="_blank" rel="noreferrer" data-cursor>
                    官网 <ArrowUpRight size={11} style={{ verticalAlign: '-1px' }} />
                  </a>
                )}
                <span className="pill">{progs.length} 项目情报</span>
              </div>
            </div>

            <div className="drawer-body">
              <div className="sub-h">五榜排名 <span className="line" /></div>
              <table className="cross-table">
                <tbody>
                  {RANKING_SOURCES.map((s) => {
                    const r = entry?.ranks.find((x) => x.source === s)
                    return (
                      <tr key={s}>
                        <th>{SRC_LABEL[s]}</th>
                        <td>
                          {r ? (
                            <>
                              <b style={{ color: 'var(--ink)' }}>#{r.rank}</b>
                              {r.score != null && <span style={{ marginLeft: 12, color: 'var(--ink-3)' }}>{r.score}</span>}
                              <span className="yr">{s === 'usnews' ? r.year+'–'+(r.year+1) : r.year}</span>
                            </>
                          ) : (
                            <span style={{ color: 'var(--ink-5)' }}>当前快照未收录</span>
                          )}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>

              <div className="sub-h">官方硕士目录 <span className="line" /></div>
              <div className="official-directory">
                <div className="official-directory-status">
                  <span className={`badge ${officialUrls.length > 0 ? 'ok' : 'wait'}`}>
                    {officialUrls.length > 0 ? '已覆盖' : feature2Coverage ? '待补' : '范围外'}
                  </span>
                  <span>{officialUrls.length > 0 ? `${officialUrls.length} 个合格 URL` : '暂无合格 URL'}</span>
                </div>
                {officialUrls.length > 0 && (
                  <div className="official-directory-links">
                    {officialUrls.slice(0, 6).map((url, index) => (
                      <a
                        className="src-link"
                        href={url}
                        target="_blank"
                        rel="noreferrer"
                        data-cursor
                        title={url}
                        key={url}
                      >
                        <ExternalLink size={12} /> 官方目录 {index + 1}
                      </a>
                    ))}
                    {officialUrls.length > 6 && <small>完整院校页另有 {officialUrls.length - 6} 个入口</small>}
                  </div>
                )}
              </div>

              <div className="sub-h">硕士项目与申请要求 <span className="line" /></div>
              {progs.length === 0 ? (
                <div className="empty coverage-empty">
                  <p>{coverage?.status === 'pending' ? '尚未发现项目目录。' : '项目情报正在补齐。'}</p>
                  <small>
                    {coverage ? `覆盖度 ${coverage.completeness}% · 更新 ${coverage.updatedAt}` : '等待加入抓取队列'}
                  </small>
                  {coverage?.indexUrl && (
                    <a className="src-link" href={coverage.indexUrl} target="_blank" rel="noreferrer" data-cursor>
                      <ExternalLink size={12} /> 查看学校入口
                    </a>
                  )}
                </div>
              ) : (
                progs.map((p) => <ProgramCard key={p.id} p={p} />)
              )}
              <div className="drawer-scroll-hint">
                <FileText size={11} style={{ verticalAlign: '-1px', marginRight: 6 }} />
                {progs.length} 条 · 未校对项目请以官方源为准。
              </div>
            </div>
          </dialog>
  )
}
