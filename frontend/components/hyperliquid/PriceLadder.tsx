import { LadderRung } from './LadderRung'
import { buildLadderRungs } from './positionLadder'
import type { HLPositionState } from '../../schemas/hyperliquid'

/**
 * The price ladder centrepiece: Target / Mark / Entry / Stop / Liq rungs ordered along
 * the price axis (side-aware), each with its distance in % (from mark) and R (from entry).
 */
export function PriceLadder({ position }: { position: HLPositionState }) {
  const rungs = buildLadderRungs(position)
  return (
    <div className="space-y-1" role="list" aria-label="Price ladder">
      <div className="mb-1 text-[10px] uppercase tracking-[0.2em] text-[var(--color-text-faint)]">
        Ladder
      </div>
      {rungs.map((rung) => (
        <div key={rung.label} role="listitem">
          <LadderRung rung={rung} />
        </div>
      ))}
    </div>
  )
}
