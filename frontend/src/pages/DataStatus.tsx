import { useMemo, useState } from 'react'
import { Database, ExternalLink, Search } from 'lucide-react'
import type { CaptureSchool, CaptureStatus } from '../types'
import { useData } from '../hooks/useData'
import { useDrawer } from '../store/drawer'
import { fold, matches } from '../data/search'

type StatusFilter = 'all' | CaptureStatus

const STATUS_ORDER: CaptureStatus[] = ['captured', 'checked-no-program', 'blocked', 'needs-review', 'pending']
const STATUS_META: Record<CaptureStatus, { label: string; note: string; className: string }> = {
  captured: { label: '已抓取项目', note: 'raw 中已有可读项目页', className: 'captured' },
  'checked-no-program': { label: '已检查无项目', note: '已保存 manifest，但未发现项目候选', className: 'checked' },
  blocked: { label: '被阻断', note: '访问失败或 WAF 阻断', className: 'blocked' },
  'needs-review': { label: '待核验 / 未抓取', note: '身份核验未完成或尚未进入 raw 抓取', className: 'review' },
  pending: { label: '未开始', note: '没有本地抓取证据', className: 'pending' },
}
const SOURCE_LABEL: Record<string, string> = { qs: 'QS', the: 'THE', arwu: 'ARWU', usnews: 'U.S. News', csrankings:'CS Rankings' }
const FIELD_LABEL: Record<string, string> = {
  requirements: '要求',
  deadline: '截止',
  applicationWindow: '窗口',
  documents: '材料',
  language: '语言',
}

function percent(value?: number): string {
  if (value == null) return '-'
  return `${Math.round(value * 100)}%`
}

function rankLabel(school: CaptureSchool): string {
  return school.rankingSources
    .map((source) => {
      const rank = school.ranks[source]?.rank
      return `${SOURCE_LABEL[source] || source.toUpperCase()} ${rank ? `#${rank}` : '-'}`
    })
    .join(' · ')
}

export default function DataStatus() {
  const { captureReport, dataManifest, uniquePrograms, feature2Summary, schoolSearch } = useData()
  const { quality } = dataManifest
  const { open } = useDrawer()
  const [filter, setFilter] = useState<StatusFilter>('all')
  const [query, setQuery] = useState('')
  const [country, setCountry] = useState('')
  const [hideMainlandChina, setHideMainlandChina] = useState(true)
  const [limit, setLimit] = useState(80)

  const countries = useMemo(
    () => Array.from(new Set(captureReport.schools.map((school) => school.country).filter(Boolean))).sort(),
    [captureReport.schools],
  )
  const filtered = useMemo(() => {
    const needle = fold(query)
    return captureReport.schools
      .filter((school) => {
        if (filter !== 'all' && school.captureStatus !== filter) return false
        if (hideMainlandChina && school.mainlandChina) return false
        if (country && school.country !== country) return false
        if (needle && !matches(fold(school.name+' '+school.country)+' '+(schoolSearch[school.canonicalId] || ''),needle)) return false
        return true
      })
      .sort((a, b) => {
        const statusDelta = STATUS_ORDER.indexOf(a.captureStatus) - STATUS_ORDER.indexOf(b.captureStatus)
        return statusDelta || a.name.localeCompare(b.name)
      })
  }, [captureReport.schools, country, filter, hideMainlandChina, query, schoolSearch])

  const summary = captureReport.summary
  const reviewCount = summary.statusCounts['needs-review'] || 0
  const visible = filtered.slice(0, limit)

  return (
    <div className="wrap data-status-page">
      <section className="data-status-intro">
        <div>
          <h1>数据状态</h1>
          <p>当前周期共 {quality.currentPrograms.toLocaleString()} 条项目记录，折叠重复的空目录项后展示 {uniquePrograms.length.toLocaleString()} 个，其中 {uniquePrograms.filter(p => p.verified).length} 个已人工核验。</p>
          {!!quality.excludedPrograms && <p>已隔离 {quality.excludedPrograms} 条非硕士或非项目页面记录，不参与申请提醒。</p>}
          <h2>榜单更新</h2>
          <div className="refresh-list">{Object.entries(dataManifest.rankingRefresh?.sources || {}).map(([key,state]) =>
            <div key={key}>
              <b>{SOURCE_LABEL[key] || key}</b><time dateTime={state.checkedAt}>{state.checkedAt.slice(0,10)}</time>
              {state.fallback ? <details><summary>沿用上次有效版本</summary>{state.reason}</details>
                : <span>{state.status === 'candidate' ? '新版待核对，仍显示原版' : '与现有快照一致'}</span>}
            </div>
          )}</div>
        </div>
      </section>

      <section className="data-status-section capture-contract">
        <div>
          <div className="sec-head" style={{ marginBottom: 22 }}>
            <div className="l">
              <h2>当前周期的申请信息</h2>
            </div>
            <p className="note">
              按去重前的项目记录统计 · 更新于 {dataManifest.dataTimestamp.slice(0,10)}
            </p>
          </div>
        </div>
        <div className="contract-grid">
          <div>
            <span>当前项目</span>
            <b className="num">{quality.currentPrograms.toLocaleString()}</b>
            <small>{dataManifest.counts.data_packages.toLocaleString()} 个院校包</small>
          </div>
          <div>
            <span>有截止日期</span>
            <b className="num">{dataManifest.quality.programsWithDeadline.toLocaleString()}</b>
            <small>投递日或明确区间终点</small>
          </div>
          <div>
            <span>有结构化要求</span>
            <b className="num">{dataManifest.quality.programsWithRequirement.toLocaleString()}</b>
            <small>缺失不解释为无要求</small>
          </div>
          <div>
            <span>有材料清单</span>
            <b className="num">{quality.programsWithMaterials.toLocaleString()}</b>
            <small>按项目勾选进度</small>
          </div>
          <div>
            <span>有明确费用</span>
            <b className="num">{quality.programsWithFeeAmount.toLocaleString()}</b>
            <small>至少一项已知金额</small>
          </div>
          <div>
            <span>待治理问题</span>
            <b className="num">{dataManifest.counts.validation_issues.toLocaleString()}</b>
            <small>{dataManifest.quality.issuesBySeverity.error || 0} 错误 · {dataManifest.quality.issuesBySeverity.warning || 0} 警告</small>
          </div>
        </div>
        <p className="subtle">主库 {dataManifest.sourceOfTruth} · 版本 {dataManifest.corpusHash.slice(0,12)} · 全库时间记录中 {quality.unknownTimelinePercent}% 日期未知</p>
      </section>

      <section className="data-status-section">
        <div>
          <div className="sec-head" style={{ marginBottom: 28 }}>
            <div className="l">
              <h2>历史采集明细 · {captureReport.generatedAt.slice(0,10)}</h2>
            </div>
            <p className="note">四榜前 500 去重后共 {summary.schools.toLocaleString()} 所院校。已抓取 {summary.rawProgramCaptured.toLocaleString()} / {summary.rawProgramCandidates.toLocaleString()} 个候选页面。</p>
          </div>
        </div>

        <p className="subtle">当时的目录审计覆盖 {feature2Summary.schools} 所学校，其中 {feature2Summary.coveredSchools} 所找到了官方入口。找到入口不代表项目已核验。</p>
        <div className="capture-stats">
          {STATUS_ORDER.map(status => (
            <button key={status} className={`capture-stat${filter === status ? ' active' : ''}`} aria-pressed={filter === status}
              onClick={() => {setFilter(filter === status ? 'all' : status); setLimit(80)}}>
              <span>{STATUS_META[status].label}</span><b className="num">{summary.statusCounts[status] || 0}</b>
            </button>
          ))}
        </div>
        <div>
          <div className="toolbar">
            <div className="data-search">
              <Search size={14} />
              <input className="field" aria-label="搜索历史采集院校" placeholder="搜索学校 / 国家" value={query} onChange={(event) => { setQuery(event.target.value); setLimit(80) }} />
            </div>
            <select className="field" aria-label="采集状态" value={filter} onChange={(event) => { setFilter(event.target.value as StatusFilter); setLimit(80) }}>
              <option value="all">全部状态</option>
              {STATUS_ORDER.map((status) => <option key={status} value={status}>{STATUS_META[status].label}</option>)}
            </select>
            <select className="field" aria-label="采集国家和地区" value={country} onChange={(event) => { setCountry(event.target.value); setLimit(80) }}>
              <option value="">全部国家</option>
              {countries.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
            <button className={`mbtn${hideMainlandChina ? ' solid' : ''}`} data-cursor onClick={() => { setHideMainlandChina((value) => !value); setLimit(80) }}>
              <Database size={13} /> {hideMainlandChina ? '已隐藏中国大陆' : '显示中国大陆'}
            </button>
          </div>
        </div>

        <div className="capture-list">
          {visible.map((school, idx) => {
            const meta = STATUS_META[school.captureStatus]
            const sourceCoverage = school.engineeringAudit.coverage
            const available = !!schoolSearch[school.canonicalId]
            return (
              <article className="capture-row" key={`${school.canonicalId}-${idx}`} onClick={available ? () => open(school.canonicalId) : undefined}>
                <div className="capture-main">
                  <div className="capture-title-line">
                    <h3>{available ? <button>{school.name}</button> : school.name+'（仅历史记录）'}</h3>
                    <span className={`capture-badge ${meta.className}`}>{meta.label}</span>
                    {school.mainlandChina && <span className="capture-badge policy">中国大陆跳过新访问</span>}
                  </div>
                  <div className="capture-meta">
                    <span>{school.country}</span>
                    <span>{rankLabel(school)}</span>
                    {school.officialReasonCodes[0] && <span>{school.officialReasonCodes[0]}</span>}
                  </div>
                  <div className="capture-evidence">
                    {school.captureStatus === 'captured' ? (
                      <span>raw 项目 {school.raw.programCaptured.toLocaleString()} / 候选 {school.raw.programCandidates.toLocaleString()}</span>
                    ) : (
                      <span>{meta.note}</span>
                    )}
                    {school.engineeringAudit.programCount > 0 && <span>工程/CS 项目 {school.engineeringAudit.programCount.toLocaleString()}</span>}
                  </div>
                </div>
                <div className="capture-fields">
                  {Object.entries(FIELD_LABEL).map(([key, label]) => (
                    <span key={key} title={`${label}覆盖`}>
                      <i>{label}</i>
                      <b className="num">{percent(sourceCoverage[key]?.coverageRate)}</b>
                    </span>
                  ))}
                </div>
                {available && <ExternalLink size={14} className="capture-open" aria-hidden="true" />}
              </article>
            )
          })}
        </div>

        {filtered.length > visible.length && (
          <div className="capture-more">
            <button className="mbtn" data-cursor onClick={() => setLimit((value) => value + 80)}>再展开 80 所</button>
            <span className="meta-line">显示 {visible.length} / {filtered.length}</span>
          </div>
        )}
        {filtered.length === 0 && <div className="empty">没有符合当前筛选条件的学校。</div>}
      </section>

      <section className="data-status-section capture-contract">
        <div>
          <div className="sec-head" style={{ marginBottom: 22 }}>
            <div className="l">
              <h2>历史申请证据覆盖率</h2>
            </div>
            <p className="note">工程/CS 项目审计只统计有项目 raw 的记录；空白字段是待补证据，不是“无要求”。</p>
          </div>
        </div>
        <div className="contract-grid">
          {Object.entries(summary.applicationAudit?.coverage || {}).map(([key, value]) => (
            <div key={key}>
              <span>{FIELD_LABEL[key] || key}</span>
              <b className="num">{value.coveredCount?.toLocaleString() || 0}</b>
              <small>{percent(value.coverageRate)} 项目有证据</small>
            </div>
          ))}
          <div>
            <span>待人工校对</span>
            <b className="num">{reviewCount}</b>
            <small>学校级身份或官方入口</small>
          </div>
        </div>
      </section>
    </div>
  )
}
