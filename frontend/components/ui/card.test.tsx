import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Card, CardContent, CardHeader, CardTitle } from './card'

describe('CardTitle', () => {
  it('renders as an <h2> by default', () => {
    render(<CardTitle>Position</CardTitle>)
    const heading = screen.getByText('Position')
    expect(heading.tagName).toBe('H2')
  })

  it('accepts an `as` override', () => {
    const { rerender } = render(<CardTitle as="h3">Sub</CardTitle>)
    expect(screen.getByText('Sub').tagName).toBe('H3')

    rerender(<CardTitle as="h1">Top</CardTitle>)
    expect(screen.getByText('Top').tagName).toBe('H1')

    rerender(<CardTitle as="p">Paragraph</CardTitle>)
    expect(screen.getByText('Paragraph').tagName).toBe('P')
  })

  it('preserves the default class string', () => {
    render(<CardTitle>Style check</CardTitle>)
    const heading = screen.getByText('Style check')
    expect(heading.className).toMatch(/uppercase/)
    expect(heading.className).toMatch(/tracking-/)
  })

  it('merges custom className with the defaults', () => {
    render(<CardTitle className="custom-token">Combined</CardTitle>)
    const heading = screen.getByText('Combined')
    expect(heading).toHaveClass('custom-token')
    expect(heading.className).toMatch(/uppercase/)
  })
})

describe('Card primitives', () => {
  it('renders Card, CardHeader, CardContent together', () => {
    render(
      <Card data-testid="root">
        <CardHeader>
          <CardTitle>Header</CardTitle>
        </CardHeader>
        <CardContent>Body</CardContent>
      </Card>,
    )
    expect(screen.getByTestId('root')).toBeInTheDocument()
    expect(screen.getByText('Header').tagName).toBe('H2')
    expect(screen.getByText('Body')).toBeInTheDocument()
  })
})
