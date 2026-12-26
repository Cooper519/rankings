import { ExternalLink } from 'lucide-react'
import type { University } from '../types'

/** 校级通则与项目要求分开展示，不加入清单、对比或倒计时。 */
export default function AdmissionGuide({ university, cycle }: { university?: University, cycle?: string }) {
  const guides = university?.admissionGuides?.filter(g => !cycle || g.cycleId === cycle)
  if (!guides?.length) return null
  return <section className="admission-guide" aria-label="校级申请说明">
    <h2>校级申请说明</h2>
    <p className="subtle">各专业可能另有要求，提交前请核对项目页。</p>
    {guides.map((g, i) => <div key={i}>
      <p>{g.summary}</p>
      <a className="src-link" href={g.url} target="_blank" rel="noreferrer">
        <ExternalLink size={13}/> {g.cycleId} · 学校原文
      </a>
      <span className="subtle"> · {g.retrievedAt.slice(0,10)} 采集 · {g.verificationStatus === 'verified' ? '已核验' : '待核对'}</span>
    </div>)}
  </section>
}
