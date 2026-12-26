import type {
  Feature2Coverage,
  CaptureReport,
  DataManifest,
  Program,
  ProgramCoverage,
  RankingEntry,
  RankingSource,
  SchoolUrlIndex,
  University,
  UniversityAliases,
} from '../types'
import { RANKING_SOURCES } from '../types'

const BASE = (import.meta as any).env?.BASE_URL || '/'

export async function loadJson<T>(path: string): Promise<T> {
  const res = await fetch(BASE + path)
  if (!res.ok) throw new Error(`load ${path} failed: ${res.status}`)
  return res.json() as Promise<T>
}

export async function loadUniversities(): Promise<Record<string, University>> {
  return loadJson<Record<string, University>>('data/universities.json')
}

export async function loadRanking(source: RankingSource): Promise<RankingEntry[]> {
  return loadJson<RankingEntry[]>(`data/rankings/${source}.json`)
}

export async function loadPrograms(): Promise<Program[]> {
  return loadJson<Program[]>('data/programs.json')
}

export async function loadUniversityAliases(): Promise<UniversityAliases> {
  return loadJson<UniversityAliases>('data/university_aliases.json')
}

export async function loadProgramCoverage(): Promise<ProgramCoverage[]> {
  return loadJson<ProgramCoverage[]>('data/program_coverage.json')
}

export async function loadDataManifest(): Promise<DataManifest> {
  return loadJson<DataManifest>('data/data-manifest.json')
}

export async function loadFeature2Coverage(): Promise<Feature2Coverage> {
  return loadJson<Feature2Coverage>('data/feature2_coverage.json')
}

export async function loadCaptureReport(): Promise<CaptureReport> {
  return loadJson<CaptureReport>('data/top500_capture_report.json')
}

export async function loadSchoolUrls(): Promise<SchoolUrlIndex> {
  return loadJson<SchoolUrlIndex>('data/school_urls.json')
}

export interface RankSummary {
  source: RankingSource
  rank: number
  score?: number | null
  year: number
}
export interface UniIndexEntry {
  id: string
  name: string
  country: string
  region: string
  ranks: RankSummary[]
}
export interface UniIndex {
  byId: Record<string, UniIndexEntry>
}

/** 学校只按明确的规范 ID 归组。名称和译名即使完全相同也不能用来拼接排名。 */
export function buildUniversityIndex(
  unis: Record<string, University>,
  rankings: Record<RankingSource, RankingEntry[]>,
  canonicalById: Record<string, string> = {},
): UniIndex {
  const byId: UniIndex['byId'] = Object.create(null)
  for (const u of Object.values(unis)) {
    const id = canonicalById[u.id] || u.id
    const school = unis[id] || u
    byId[u.id] = byId[id] ??= { id, name: school.name.en, country: school.country, region: school.region, ranks: [] }
  }
  for (const source of RANKING_SOURCES) {
    for (const row of rankings[source]) {
      const entry = byId[row.universityId]
      if (!entry || entry.ranks.some(r => r.source === source)) {
        throw new Error('榜单院校 ID 缺失或冲突：' + source + ' / ' + row.universityId)
      }
      entry.ranks.push({source, rank: row.rank, score: row.score, year: row.year})
    }
  }
  return { byId }
}
