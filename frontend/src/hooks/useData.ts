import { createContext, useContext } from 'react'
import { classify, fold, schoolWords, programWords } from '../data/search'
import { bindAliases } from '../store/likes'
import type {
  Feature2Coverage,
  Feature2CoverageSchool,
  Feature2CoverageSummary,
  CaptureReport,
  DataManifest,
  Program,
  ProgramCoverage,
  RankingEntry,
  RankingSource,
  SchoolUrlIndex,
  SchoolUrlRecord,
  University,
} from '../types'
import { RANKING_SOURCES } from '../types'
import {
  buildUniversityIndex,
  loadFeature2Coverage,
  loadCaptureReport,
  loadDataManifest,
  loadPrograms,
  loadProgramCoverage,
  loadRanking,
  loadSchoolUrls,
  loadUniversityAliases,
  loadUniversities,
  type UniIndex,
} from '../data/loaders'

export interface DataSource {
  unis: Record<string, University>
  rankings: Record<RankingSource, RankingEntry[]>
  programs: Program[]
  /** 折叠同校同周期的空目录记录，不合并不同校区或不同申请条件。 */
  uniquePrograms: Program[]
  index: UniIndex
  /** 至少出现在一张榜单中的规范院校 ID。 */
  rankedIds: Set<string>
  /** 同一院校的不同榜单 ID 指向同一个项目列表。 */
  programsByUni: Record<string, Program[]>
  /** 按规范 ID 关联的院校项目覆盖率。 */
  coverageByUni: Record<string, ProgramCoverage>
  /** 原始目录审计与汇总。 */
  feature2Coverage: Feature2Coverage
  feature2CoverageByUni: Record<string, Feature2CoverageSchool>
  feature2Summary: Feature2CoverageSummary
  /** 四榜的历史采集记录，不代表当前项目覆盖率。 */
  captureReport: CaptureReport
  schoolUrls: SchoolUrlIndex
  dataManifest: DataManifest
  schoolUrlByUni: Record<string, SchoolUrlRecord>
  canonicalById: Record<string, string>
  /** 上榜的欧洲目标院校，每校只保留规范 ID。 */
  europeIds: string[]
  ready: boolean
  today?: string
  schoolSearch: Record<string, string>
  programSearch: Record<string, string>
  byProgramId: Record<string, Program>
}


export const DataContext = createContext<DataSource | null>(null)
export function useData(): DataSource {
  const data = useContext(DataContext)
  if (!data) throw new Error('请在数据加载完成后读取项目')
  return data
}

const EUROPE_REGIONS = new Set(['Western Europe', 'Northern Europe', 'Southern Europe', 'Eastern Europe'])
const EXCLUDE = new Set(['China', 'United States', 'USA', 'United Kingdom', 'Australia', 'Ireland'])

export function isEuropeTarget(u: University): boolean {
  return !EXCLUDE.has(u.country) && EUROPE_REGIONS.has(u.region)
}

let inflight: Promise<DataSource> | null = null
export function loadData() {
  return inflight ??= assemble().catch(error => {
    inflight = null
    console.error(new Date().toISOString(), '数据加载失败', error)
    throw error
  })
}

async function assemble(): Promise<DataSource> {
  const [schools, rawPrograms, aliases, coverage, feature2Coverage, captureReport, schoolUrls, dataManifest, ...rows] =
    await Promise.all([loadUniversities(), loadPrograms(), loadUniversityAliases(), loadProgramCoverage(),
      loadFeature2Coverage(), loadCaptureReport(), loadSchoolUrls(), loadDataManifest(), ...RANKING_SOURCES.map(loadRanking)])
  const rankings = Object.fromEntries(RANKING_SOURCES.map((key, i) => [key, rows[i]])) as Record<RankingSource, RankingEntry[]>
  // 地址栏和旧备份中的未知 ID 不能命中对象原型上的同名属性。
  const unis: DataSource['unis'] = Object.assign(Object.create(null), schools)
  // 原始校址保留给采集与核对，站内搜索、对比、收藏和导出不能把冲突地址当作招生来源。
  const conflicts = new Map<string, string>()
  for (const u of Object.values(unis)) {
    if (!u.websiteConflict) continue
    conflicts.set(u.id, u.website)
    unis[u.id] = { ...u, website:'' }
  }
  const canonicalById = Object.assign(Object.create(null), aliases.canonicalById) as Record<string,string>
  const canon = (id: string) => canonicalById[id] || id
  const index = buildUniversityIndex(unis, rankings, canonicalById)
  const rankedIds = new Set(rows.flat().map(e => canon(e.universityId)))
  const europeIds = [...rankedIds].filter(id => isEuropeTarget(unis[id]))
  const schoolSearch: DataSource['schoolSearch'] = Object.create(null)
  const programSearch: DataSource['programSearch'] = Object.create(null)
  const groups = new Map<string, Program[]>()
  const programs = rawPrograms.map(raw => {
    const p = classify(raw)
    const blocked = conflicts.get(p.universityId)
    if (!blocked || p.sourceUrl !== blocked) return p
    return { ...p, sourceUrl:'', sourceConflict:true,
      evidenceUrls:p.evidenceUrls?.filter(url => url !== blocked) }
  })
  const byProgramId: DataSource['byProgramId'] = Object.create(null)
  for (const u of Object.values(unis)) {
    const id = canon(u.id)
    schoolSearch[id] = [schoolSearch[id], schoolWords(u,id)].join(' ')
    if (!unis[id].websiteConflict && !unis[id].website && u.website) unis[id].website = u.website
  }
  for (const board of rows) for (const e of board) schoolSearch[canon(e.universityId)] += ' ' + fold(e.name)
  for (const p of programs) {
    byProgramId[p.id] = p
    const id = canon(p.universityId)
    if (!groups.has(id)) groups.set(id, [])
    groups.get(id)!.push(p)
    programSearch[p.id] = schoolSearch[id] + ' ' + programWords(p)
  }
  const programsByUni: DataSource['programsByUni'] = Object.create(null)
  const uniquePrograms: Program[] = []
  for (const [id, group] of groups) {
    programsByUni[id] = catalogEntries(group,unis).sort((a,b) => information(b) - information(a))
    uniquePrograms.push(...programsByUni[id])
  }
  const coverageByUni = Object.fromEntries(coverage.map(r => [r.universityId, r]))
  const feature2CoverageByUni: DataSource['feature2CoverageByUni'] = Object.create(null)
  const schoolUrlByUni: DataSource['schoolUrlByUni'] = Object.create(null)
  for (const row of feature2Coverage.schools) {
    const id = canon(row.canonicalId)
    if (!feature2CoverageByUni[id] || row.urlCount > feature2CoverageByUni[id].urlCount) feature2CoverageByUni[id] = row
  }
  for (const row of schoolUrls.schools) {
    const id = canon(row.canonicalId)
    if (!schoolUrlByUni[id] || row.verificationStatus === 'verified') schoolUrlByUni[id] = row
  }
  for (const id of Object.keys(unis)) {
    const cid = canon(id)
    programsByUni[id] = programsByUni[cid] || []
    coverageByUni[id] = coverageByUni[cid]
    feature2CoverageByUni[id] = feature2CoverageByUni[cid]
    schoolUrlByUni[id] = schoolUrlByUni[cid]
    schoolSearch[id] = schoolSearch[cid]
  }
  bindAliases(canonicalById)
  return {unis, rankings, programs, uniquePrograms, byProgramId, index, rankedIds, programsByUni,
    coverageByUni, feature2Coverage, feature2CoverageByUni, feature2Summary: feature2Coverage.summary,
    captureReport, schoolUrls, dataManifest, schoolUrlByUni, canonicalById, europeIds, schoolSearch, programSearch, ready: true}
}

/** 旧院校包常只有校方首页和项目名称。若另有唯一的项目证据，列表只展示后者，旧 ID 仍可直接访问。 */
export function catalogEntries(group: Program[], unis: Record<string, University>) {
  const key = (p: Program) => JSON.stringify([p.program.trim().toLowerCase(),p.campusId,p.cycleId])
  const subject = (p: Program) => p.subjectInferred || p.subject === 'General' ? undefined : p.subject
  const detailed = new Map<string,Program | null>()
  for (const p of group) {
    // 校方首页可能仍是项目入口；按字段核对申请指南等独立来源，不能只凭链接判断。
    const hasSource = (url?: string) => !!url && url !== unis[p.universityId].website
    if ((p.materials.length && p.materialVerificationStatus !== 'rejected' && hasSource(p.materialSourceUrl)) ||
        (Object.values(p.requirements).some(Boolean) && p.requirementVerificationStatus !== 'rejected' &&
          (hasSource(p.requirementSourceUrl) || Object.values(p.requirementSourceUrls || {}).some(hasSource))) ||
        p.timeline?.some(t => t.dateType !== 'unknown' && t.verificationStatus !== 'rejected' && hasSource(t.sourceUrl)) ||
        p.fees?.some(f => f.amount && f.amount !== 'unknown' && f.verificationStatus !== 'rejected' && hasSource(f.sourceUrl))) {
      const name = key(p)
      detailed.set(name,detailed.has(name) ? null : p)
    }
  }
  const seen = new Set<string>()
  return group.filter(p => {
    if (!p.campusId || !p.cycleId || p.sourceUrl !== unis[p.universityId].website || p.verified ||
      p.materials.length || p.deadlines.length || p.applicationWindows?.length || p.fees?.length ||
      Object.values(p.requirements).some(Boolean) || p.requirementNotes ||
      p.timeline?.some(t => t.dateType !== 'unknown') || p.evidenceUrls?.some(url => url !== p.sourceUrl)) return true
    const name = key(p)
    const detail = detailed.get(name)
    // 旧目录常只标“语言必需”，仅当另一条记录覆盖所有已知条件和明确方向时才折叠。
    const statusKeys = ['language','gre','gmat','academic'] as const
    const statuses = statusKeys.map(k => p.requirementStatus?.[k] || 'unknown')
    if (detail && (!subject(p) || subject(p) === subject(detail)) && statuses.every((value,i) =>
      value === 'unknown' || value === detail.requirementStatus?.[statusKeys[i]])) return false
    const entry = JSON.stringify([name,p.sourceUrl,subject(p),statuses])
    if (seen.has(entry)) return false
    seen.add(entry)
    return true
  })
}

/** 优先呈现能直接核对申请信息的项目，未知字段不增加权重。 */
export function information(p: Program) {
  return Number(p.verified) * 16 + Number(p.materials.length > 0) * 8 +
    Number(p.deadlines.length > 0) * 4 + Number(Object.values(p.requirements).some(Boolean)) * 2 + Number(!!p.fees?.length)
}

/** 从实际榜单读取版本；U.S. News 的 year 表示跨年版的起始年份。 */
export function rankingEdition(source: RankingSource, entries: RankingEntry[] = []): string {
  const year = entries[0]?.year
  if (!year) return '—'
  return source === 'usnews' ? `${year}–${year + 1}` : String(year)
}
