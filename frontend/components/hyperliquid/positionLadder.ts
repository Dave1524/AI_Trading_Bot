import { pnlTone, type PnlTone } from '../../lib/pnlTone'
import type { HLPositionState } from '../../schemas/hyperliquid'

export type LadderRungKind = 'target' | 'mark' | 'entry' | 'stop' | 'liq'
export type RungTone = PnlTone | 'accent'

export type LadderRungModel = {
  kind: LadderRungKind
  label: string
  price: number | null
  distancePct: number | null
  distanceR: number | null
  tone: RungTone
  isMark: boolean
}

/**
 * Order a position's price rungs into a ladder: priced rungs (target/mark/entry/stop)
 * sorted high→low so the axis reads correctly for both sides (a SHORT's stop sits above
 * its target), with the liquidation rung pinned at the bottom (always "—" at 1x paper).
 */
export function buildLadderRungs(position: HLPositionState): LadderRungModel[] {
  const priced: LadderRungModel[] = []
  if (position.targetPx != null) {
    priced.push(_rung('target', 'Target', position.targetPx, position.targetDistancePct, position.targetDistanceR, 'success'))
  }
  priced.push({ ..._rung('mark', 'Mark', position.markPrice, null, null, pnlTone(position.unrealizedPnlUsd)), isMark: true })
  priced.push(_rung('entry', 'Entry', position.entryPrice, null, null, 'accent'))
  if (position.stopPx != null) {
    priced.push(_rung('stop', 'Stop', position.stopPx, position.stopDistancePct, position.stopDistanceR, 'danger'))
  }
  priced.sort((a, b) => (b.price ?? 0) - (a.price ?? 0))
  return [...priced, _rung('liq', 'Liq', position.liqPx ?? null, null, null, 'neutral')]
}

function _rung(
  kind: LadderRungKind,
  label: string,
  price: number | null,
  distancePct: number | null | undefined,
  distanceR: number | null | undefined,
  tone: RungTone,
): LadderRungModel {
  return { kind, label, price, distancePct: distancePct ?? null, distanceR: distanceR ?? null, tone, isMark: false }
}
