import { daysUntil, countdownLabel, toneFor, groupLabel, roundLabel } from '../utils/countdown'
export { daysUntil, countdownLabel, toneFor, groupLabel }

export default function CountdownPill({ date, round, beforeDate, ...group }: { date: string; round?: string; beforeDate?: boolean; applicantGroup?: string; rawApplicantGroup?: string }) {
  const days = daysUntil(date)
  const label = roundLabel({...group, round})
  return <span className="dl-row">
    {label && <span className="rnd">{label}</span>}
    <time className="dt" dateTime={date}>{date}{beforeDate && ' 前'}</time>
    <span className={'cd ' + toneFor(beforeDate && days === 0 ? -1 : days)}>{countdownLabel(days,beforeDate)}</span>
  </span>
}
