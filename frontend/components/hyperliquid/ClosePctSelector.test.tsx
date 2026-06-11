import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ClosePctSelector } from './ClosePctSelector'

function renderSelector(overrides: Partial<Parameters<typeof ClosePctSelector>[0]> = {}) {
  const onClosePct = vi.fn()
  render(
    <ClosePctSelector
      positionSize={0.5}
      markPrice={50_000}
      disabled={false}
      onClosePct={onClosePct}
      {...overrides}
    />,
  )
  return onClosePct
}

describe('ClosePctSelector', () => {
  it('renders the 25/50/75 chips and a free % input', () => {
    renderSelector()
    for (const chip of ['25%', '50%', '75%']) {
      expect(screen.getByRole('button', { name: chip })).toBeInTheDocument()
    }
    expect(screen.getByLabelText('Close percent')).toBeInTheDocument()
  })

  it('previews size and USD for the selected percentage', () => {
    renderSelector()
    fireEvent.click(screen.getByRole('button', { name: '50%' }))
    // 0.5 × 50% = 0.25 → 0.25 × 50_000 = 12_500 USD
    expect(screen.getByText(/0\.2500/)).toBeInTheDocument()
    expect(screen.getByText(/12,500(\.00)? USD/)).toBeInTheDocument()
  })

  it('emits the chip fraction on confirm', () => {
    const onClosePct = renderSelector()
    fireEvent.click(screen.getByRole('button', { name: '75%' }))
    fireEvent.click(screen.getByRole('button', { name: /close 75%/i }))
    expect(onClosePct).toHaveBeenCalledWith(0.75)
  })

  it('emits a free-typed fraction on confirm', () => {
    const onClosePct = renderSelector()
    fireEvent.change(screen.getByLabelText('Close percent'), { target: { value: '33' } })
    fireEvent.click(screen.getByRole('button', { name: /close 33%/i }))
    expect(onClosePct).toHaveBeenCalledWith(0.33)
  })

  it('blocks confirm for an invalid percentage', () => {
    renderSelector()
    fireEvent.change(screen.getByLabelText('Close percent'), { target: { value: '0' } })
    expect(screen.getByRole('button', { name: /close 0%/i })).toBeDisabled()
    expect(screen.getByText(/enter 1–100%/i)).toBeInTheDocument()
  })

  it('disables everything when disabled', () => {
    renderSelector({ disabled: true })
    expect(screen.getByRole('button', { name: '25%' })).toBeDisabled()
    expect(screen.getByLabelText('Close percent')).toBeDisabled()
  })
})
