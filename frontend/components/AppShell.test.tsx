import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, expect, it, vi } from 'vitest'

import { AppShell, type AppShellProps } from './AppShell'

const navItems = [
  { to: '/hyperliquid', label: 'Hyperliquid' },
  { to: '/command', label: 'Command Center' },
] as const

function baseProps(overrides: Partial<AppShellProps> = {}): AppShellProps {
  return {
    botState: 'running',
    currentTime: '12:34:56',
    theme: 'dark',
    showConfirm: false,
    error: null,
    navItems,
    onThemeToggle: vi.fn(),
    onConfirmStart: vi.fn().mockResolvedValue(undefined),
    onDismissConfirm: vi.fn(),
    onDismissError: vi.fn(),
    ...overrides,
    children: overrides.children ?? <div data-testid="child">page content</div>,
  }
}

function renderShell(overrides: Partial<AppShellProps> = {}) {
  return render(
    <MemoryRouter>
      <AppShell {...baseProps(overrides)} />
    </MemoryRouter>,
  )
}

describe('AppShell', () => {
  it('renders the AppHeader exactly once', () => {
    renderShell()
    expect(screen.getAllByTestId('app-topbar')).toHaveLength(1)
  })

  it('renders children inside <main>', () => {
    renderShell()
    const main = screen.getByRole('main')
    expect(main).toContainElement(screen.getByTestId('child'))
  })

  it('marks the layout with hyperliquid-layout testid by default', () => {
    renderShell()
    expect(screen.getByTestId('hyperliquid-layout')).toBeInTheDocument()
    expect(screen.queryByTestId('dashboard-layout')).not.toBeInTheDocument()
  })

  it('marks the layout with dashboard-layout testid when fixedHeight is true', () => {
    renderShell({ fixedHeight: true })
    expect(screen.getByTestId('dashboard-layout')).toBeInTheDocument()
    const main = screen.getByRole('main')
    expect(main.style.height).toBe('calc(100vh - 62px)')
  })

  it('omits the explicit main height when fixedHeight is false', () => {
    renderShell()
    const main = screen.getByRole('main')
    expect(main.style.height).toBe('')
    expect(main.style.minHeight).toBe('calc(100vh - 62px)')
  })

  it('renders the error toast when an error is present', () => {
    renderShell({ error: 'Failed to start bot' })
    expect(screen.getByText('Failed to start bot')).toBeInTheDocument()
  })

  it('hides the error toast when error is null', () => {
    renderShell({ error: null })
    expect(screen.queryByText(/failed/i)).not.toBeInTheDocument()
  })

  it('renders the confirm overlay when showConfirm is true', () => {
    renderShell({ showConfirm: true })
    expect(screen.getByText(/Launch Legacy Bot Stack/i)).toBeInTheDocument()
  })
})
