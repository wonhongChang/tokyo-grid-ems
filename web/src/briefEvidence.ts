import type { AIDailyReport } from './types'
import type { Locale } from './i18n'

export type BriefNode = string | [string, Record<string, string>, ...BriefNode[]]
export type Tag = Exclude<BriefNode, string>
export const isTag = (n: BriefNode): n is Tag => Array.isArray(n)
export const children = (n: Tag) => n.slice(2) as BriefNode[]
export function byId(nodes: BriefNode[], id: string): Tag | undefined {
  for (const node of nodes) if (isTag(node)) {
    if (node[1].id === id) return node
    const found = byId(children(node), id)
    if (found) return found
  }
}

export type Slot = {hour: number; actual: number; published: number; tepco: number; error: number; tepcoError: number}

// v8 archives store the Python action as display text. Only reflow its known
// no-priority template when the original count matches the saved evidence.
export function revisionOnlyCount(message: BriefNode[], checks: Tag | undefined, locale: Locale): number | null {
  if (message.length !== 1 || typeof message[0] !== 'string' || checks?.[1].id !== 'check') return null
  const hours = new Set<string>()
  function visit(n: Tag): boolean {
    const key = n[1]['data-id']
    if (!key) return children(n).filter(isTag).every(visit)
    if (n[0] !== 'tr' || n[1].id !== 'row-'+key || !/^check\/(?:[01]\d|2[0-3]):00\/vintage$/.test(key) || hours.has(key)) return false
    hours.add(key)
    return true
  }
  if (!visit(checks) || !hours.size) return null
  const count = hours.size
  const archived = {
    en:`No priority check of published point accuracy or interval exceptions. Separately, ${count} target hours meet the published-vs-recalculated gap criterion; look up original issues only if investigating revisions.`,
    ko:`공개 점예측과 구간 이탈에 우선 점검할 사항은 없습니다. 별도로 ${count}개 대상 시각에서 공개선과 재계산선 차이가 확인 기준을 넘었습니다. 발행 이력을 조사할 때만 원 발행본을 확인하세요.`,
    ja:`公開点予測と区間逸脱について優先点検はありません。別に${count}対象時刻で公開予測と再計算の差が確認基準に該当します。改定を調査する場合に限り当初の発行記録を確認してください。`,
  }
  return message[0] === archived[locale] ? count : null
}
const fields = ['actual', 'published', 'tepco', 'error', 'tepcoError'] as const
export function cellText(row: Tag, field: string): string | null {
  const cells = children(row).filter(isTag).filter(n => n[0] === 'td' && n[1]['data-field'] === field)
  const value = cells[0]?.[2]
  return cells.length === 1 && cells[0].length === 3 && typeof value === 'string' ? value : null
}
export function cellNumber(row: Tag, field: string): number | null {
  const raw = cellText(row, field)
  if (raw === null || !/^-?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(raw)) return null
  const value = Number(raw.replace(/,/g, ''))
  return Number.isFinite(value) ? value : null
}
function readPoint(row: Tag, hour: number): Slot | null {
  const p = {hour} as Slot
  for (const f of fields) {
    const value = cellNumber(row, f)
    if (value === null) return null
    p[f] = value
  }
  return p
}

// Read only Python's labelled, already verified table cells in the frozen brief.
// Never parse translated prose, substitute a recent file, or bridge a missing hour.
export function chartSlots(nodes: BriefNode[], report: AIDailyReport): (Slot | null)[] | null {
  const group = byId(nodes, 'point')
  if (!group || group[0] !== 'details') return null
  const slots = Array<Slot | null>(24).fill(null)
  function visit(n: Tag): boolean {
    if (n[0] !== 'tr' || !n[1]['data-id']) return children(n).filter(isTag).every(visit)
    const key = n[1]['data-id'], m = /^point\/([01]\d|2[0-3]):00$/.exec(key)
    if (!m || n[1].id !== 'row-'+key || slots[+m[1]]) return false
    return !!(slots[+m[1]] = readPoint(n, +m[1]))
  }
  const expected = report.operationsBrief?.sampleHours === undefined ? report.dataQuality.comparableHours : report.operationsBrief.sampleHours
  return visit(group) && slots.some(Boolean) && slots.filter(Boolean).length === expected ? slots : null
}

export function verifiedAdvice(nodes: BriefNode[], report: AIDailyReport): Tag | undefined {
  const v=report.operationsBrief, g=report.generator, meta=g.advisory
  const model = meta?.model ?? (g.provider === 'openai' ? g.model : null)
  const note = byId(nodes,'luna')
  if (v?.advisoryStatus !== 'selected' || model !== 'gpt-6-luna' || !note ||
      (meta && (meta.provider !== 'openai' || meta.status !== 'selected' || meta.attempted !== true)) || !Array.isArray(v.selection)) return
  return v.selection.some(s => s && typeof s.relation === 'string' &&
    ((s.claim === 'published_closer' && s.relation.startsWith('vintage/')) ||
     (s.claim === 'opposite_directions' && s.relation.startsWith('change/'))) &&
    byId(nodes,'row-'+s.relation) && children(note).filter(isTag).some(a => a[0] === 'a' && a[1].href === '#row-'+s.relation)) ? note : undefined
}
