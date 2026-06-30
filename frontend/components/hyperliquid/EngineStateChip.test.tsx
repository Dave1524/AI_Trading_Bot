import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { EngineStateChip } from './EngineStateChip'

describe('EngineStateChip', () => {
  it.each([
    ['FILLED', 'Filling'],
    ['STOP_VERIFIED', 'Protected'],
    ['ACTIVE', 'Protected'],
    ['TRAILING', 'Trailing'],
    ['PARTIAL_EXIT', 'Scaling out'],
    ['FULL_EXIT', 'Closed'],
  ])('maps lifecycle %s to %s', (lifecycle, label) => {
    render(<EngineStateChip lifecycle={lifecycle} />)
    expect(screen.getByText(label)).toBeInTheDocument()
  })

  it('renders nothing when lifecycle is null', () => {
    const { container } = render(<EngineStateChip lifecycle={null} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('keeps the raw lifecycle code in the title for unknown states', () => {
    render(<EngineStateChip lifecycle="WEIRD" />)
    expect(screen.getByText('WEIRD')).toHaveAttribute('title', 'WEIRD')
  })
})
