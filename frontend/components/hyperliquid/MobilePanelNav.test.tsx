import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { MobilePanelNav } from './MobilePanelNav'

const _panels = [
  { id: 'chart', label: 'Chart' },
  { id: 'orderBook', label: 'Order Book' },
] as const

describe('MobilePanelNav', () => {
  it('fires onChange with the chosen panel id when clicked', () => {
    const onChange = vi.fn()
    render(<MobilePanelNav panels={_panels} current="chart" onChange={onChange} />)
    fireEvent.click(screen.getByRole('button', { name: /order book/i }))
    expect(onChange).toHaveBeenCalledWith('orderBook')
  })

  it('renders a button for each panel', () => {
    render(<MobilePanelNav panels={_panels} current="chart" onChange={vi.fn()} />)
    expect(screen.getAllByRole('button')).toHaveLength(2)
  })

  it('applies the className passed in', () => {
    const { container } = render(
      <MobilePanelNav panels={_panels} current="chart" onChange={vi.fn()} className="lg:hidden" />,
    )
    expect(container.firstChild).toHaveClass('lg:hidden')
  })
})
