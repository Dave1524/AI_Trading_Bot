import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { PanelHeader } from './panel-header'

describe('PanelHeader', () => {
  it('renders the title', () => {
    render(<PanelHeader title="Master Control" />)
    expect(screen.getByText('Master Control')).toBeInTheDocument()
  })

  it('renders an optional right slot', () => {
    render(
      <PanelHeader title="Quick Stats" right={<button type="button">Reset</button>} />,
    )
    expect(screen.getByRole('button', { name: 'Reset' })).toBeInTheDocument()
  })

  it('omits the right slot when not provided', () => {
    render(<PanelHeader title="Compact" />)
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('renders the optional subtitle', () => {
    render(<PanelHeader title="Pipeline" subtitle="docker running" />)
    expect(screen.getByText('docker running')).toBeInTheDocument()
  })

  it('applies the passed className to the root', () => {
    render(<PanelHeader title="Style" className="custom-panel" />)
    expect(screen.getByText('Style').closest('.custom-panel')).not.toBeNull()
  })
})
