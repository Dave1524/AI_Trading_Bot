import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { PillTabs } from './pill-tabs'

const options = [
  { value: '1m', label: '1m' },
  { value: '5m', label: '5m' },
  { value: '15m', label: '15m' },
] as const

type Tf = (typeof options)[number]['value']

describe('PillTabs', () => {
  it('renders every option as a button', () => {
    render(<PillTabs<Tf> value="1m" onChange={vi.fn()} options={options} />)
    options.forEach((opt) => {
      expect(screen.getByRole('button', { name: opt.label })).toBeInTheDocument()
    })
  })

  it('marks the active option with aria-pressed=true', () => {
    render(<PillTabs<Tf> value="5m" onChange={vi.fn()} options={options} />)
    expect(screen.getByRole('button', { name: '5m' })).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: '1m' })).toHaveAttribute('aria-pressed', 'false')
  })

  it('calls onChange with the option value when clicked', () => {
    const onChange = vi.fn()
    render(<PillTabs<Tf> value="1m" onChange={onChange} options={options} />)
    fireEvent.click(screen.getByRole('button', { name: '15m' }))
    expect(onChange).toHaveBeenCalledWith('15m')
  })

  it('does not call onChange when clicking the already-active option', () => {
    const onChange = vi.fn()
    render(<PillTabs<Tf> value="1m" onChange={onChange} options={options} />)
    fireEvent.click(screen.getByRole('button', { name: '1m' }))
    expect(onChange).not.toHaveBeenCalled()
  })
})
