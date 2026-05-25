import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { SectionLabel } from './section-label'

describe('SectionLabel', () => {
  it('renders as a <span> by default', () => {
    render(<SectionLabel>Master Control</SectionLabel>)
    expect(screen.getByText('Master Control').tagName).toBe('SPAN')
  })

  it.each(['div', 'h2', 'h3'] as const)('honours the `as` override (%s)', (tag) => {
    render(<SectionLabel as={tag}>Tag check</SectionLabel>)
    expect(screen.getByText('Tag check').tagName).toBe(tag.toUpperCase())
  })

  it('applies tracking + uppercase classes', () => {
    render(<SectionLabel>Style</SectionLabel>)
    const node = screen.getByText('Style')
    expect(node.className).toMatch(/uppercase/)
    expect(node.className).toMatch(/tracking-/)
  })

  it('merges custom className with defaults', () => {
    render(<SectionLabel className="custom-tag">Merge</SectionLabel>)
    const node = screen.getByText('Merge')
    expect(node).toHaveClass('custom-tag')
    expect(node.className).toMatch(/uppercase/)
  })
})
