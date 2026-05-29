import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom'

import { PrimaryNav } from './PrimaryNav'

const navItems = [
  { to: '/hyperliquid', label: 'Hyperliquid' },
  { to: '/command', label: 'Command Center' },
  { to: '/polymarket', label: 'Polymarket' },
  { to: '/charts', label: 'Charts' },
  { to: '/latency', label: 'Latency' },
  { to: '/agents', label: 'Agents' },
] as const

function Harness({ initialPath = '/hyperliquid' }: { initialPath?: string }) {
  return (
    <MemoryRouter initialEntries={[initialPath]}>
      <PrimaryNav items={navItems} />
      <Routes>
        <Route path="*" element={<Nav />} />
      </Routes>
    </MemoryRouter>
  )
}

function Nav() {
  const navigate = useNavigate()
  return (
    <button type="button" data-testid="programmatic-nav" onClick={() => navigate('/charts')}>
      go
    </button>
  )
}

afterEach(() => {
  cleanup()
})

describe('PrimaryNav', () => {
  it('renders all six routes as links', () => {
    render(<Harness />)
    for (const item of navItems) {
      expect(screen.getByRole('link', { name: item.label })).toHaveAttribute('href', item.to)
    }
  })

  it('exposes a disclosure button for mobile', () => {
    render(<Harness />)
    const toggle = screen.getByRole('button', { name: /open navigation/i })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(toggle).toHaveAttribute('aria-controls')
  })

  it('toggles aria-expanded and reveals the mobile panel on click', () => {
    render(<Harness />)
    const toggle = screen.getByRole('button', { name: /open navigation/i })
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    const panel = screen.getByTestId('primary-nav-mobile-panel')
    expect(panel).toBeInTheDocument()
    expect(panel.getAttribute('id')).toBe(toggle.getAttribute('aria-controls'))
  })

  it('closes the mobile panel after a route change', () => {
    render(<Harness />)
    const toggle = screen.getByRole('button', { name: /open navigation/i })
    fireEvent.click(toggle)
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    act(() => {
      fireEvent.click(screen.getByTestId('programmatic-nav'))
    })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByTestId('primary-nav-mobile-panel')).not.toBeInTheDocument()
  })

  it('moves focus into the first nav link when opened', () => {
    render(<Harness />)
    fireEvent.click(screen.getByRole('button', { name: /open navigation/i }))
    const panel = screen.getByTestId('primary-nav-mobile-panel')
    const firstLink = panel.querySelectorAll('a')[0]
    expect(firstLink).toBeDefined()
    expect(document.activeElement).toBe(firstLink)
  })
})
