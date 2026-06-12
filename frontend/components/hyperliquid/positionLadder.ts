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
  isFilled?: boolean
  isRunner?: boolean
}

/**
 * Order a position's price rungs into a ladder: priced rungs (target/mark/entry/stop)
 * sorted high→low so the axis reads correctly for both sides (a SHORT's stop sits above
 * its target), with the liquidation rung pinned at the bottom (always "—" at 1x paper).
 */
export function buildLadderRungs(position: HLPositionState): LadderRungModel[] {
  const priced: LadderRungModel[] = []
  const targets = position.tpTargetsPx ?? (position.targetPx != null ? [position.targetPx] : [])
  const filled = position.tranchesFilled ?? 0
  const isRunnerMode = targets.length > 0 && filled >= targets.length && (position.runnerFraction ?? 0) > 0

  targets.forEach((px, i) => {
    const label = targets.length === 1 ? 'Target' : `TP${i + 1}`
    const isFilled = i < filled
    const isNext = i === filled
    priced.push({
      kind: 'target',
      label,
      price: px,
      distancePct: isNext ? (position.targetDistancePct ?? null) : null,
      distanceR: isNext ? (position.targetDistanceR ?? null) : null,
      tone: isFilled ? 'neutral' : 'success',
      isMark: false,
      isFilled,
    })
  })

  priced.push({
    kind: 'mark',
    label: 'Mark',
    price: position.markPrice,
    distancePct: null,
    distanceR: null,
    tone: pnlTone(position.unrealizedPnlUsd),
    isMark: true,
    isRunner: isRunnerMode || undefined,
  })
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
