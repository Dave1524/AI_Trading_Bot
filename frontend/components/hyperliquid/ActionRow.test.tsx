import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ActionRow } from './ActionRow'

function renderRow(overrides: Partial<Parameters<typeof ActionRow>[0]> = {}) {
  const handlers = {
    onStopBreakeven: vi.fn(),
    onAdjustStop: vi.fn(),
    onAdjustTarget: vi.fn(),
  }
  render(
    <ActionRow
      disabled={false}
      currentStopPx={49_750}
      currentTargetPx={50_500}
      {...handlers}
      {...overrides}
    />,
  )
  return handlers
}

describe('ActionRow', () => {
  it('emits stop-breakeven on click', () => {
    const handlers = renderRow()
    fireEvent.click(screen.getByRole('button', { name: /stop → be/i }))
    expect(handlers.onStopBreakeven).toHaveBeenCalledTimes(1)
  })

  it('emits an adjusted stop price and clears the input', () => {
    const handlers = renderRow()
    const input = screen.getByLabelText('Stop price')
    fireEvent.change(input, { target: { value: '49900' } })
    fireEvent.click(screen.getByRole('button', { name: /set stop/i }))
    expect(handlers.onAdjustStop).toHaveBeenCalledWith(49_900)
    expect(input).toHaveValue('')
  })

  it('allows target 0 (trail-only) but not stop 0', () => {
    const handlers = renderRow()
    fireEvent.change(screen.getByLabelText('Target price'), { target: { value: '0' } })
    fireEvent.click(screen.getByRole('button', { name: /set target/i }))
    expect(handlers.onAdjustTarget).toHaveBeenCalledWith(0)

    fireEvent.change(screen.getByLabelText('Stop price'), { target: { value: '0' } })
    expect(screen.getByRole('button', { name: /set stop/i })).toBeDisabled()
  })

  it('blocks apply while the input is empty or disabled', () => {
    renderRow({ disabled: true })
    expect(screen.getByRole('button', { name: /stop → be/i })).toBeDisabled()
    expect(screen.getByRole('button', { name: /set stop/i })).toBeDisabled()
  })
})
