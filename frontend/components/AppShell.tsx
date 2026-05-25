import type { ReactNode } from 'react'

import { PrimaryNav } from './hyperliquid/PrimaryNav'
import type { BotState } from '../types'

export type Theme = 'light' | 'dark'

export type NavItem = { to: string; label: string }

const STATUS_COLOR: Record<BotState, string> = {
  stopped: 'var(--status-stopped)',
  starting: 'var(--status-starting)',
  running: 'var(--status-running)',
  stopping: 'var(--status-stopping)',
}

export type AppShellProps = {
  botState: BotState
  currentTime: string
  theme: Theme
  showConfirm: boolean
  error: string | null
  navItems: readonly NavItem[]
  onThemeToggle: () => void
  onConfirmStart: () => Promise<void>
  onDismissConfirm: () => void
  onDismissError: () => void
  fixedHeight?: boolean
  children: ReactNode
}

export function AppShell({
  botState,
  currentTime,
  theme,
  showConfirm,
  error,
  navItems,
  onThemeToggle,
  onConfirmStart,
  onDismissConfirm,
  onDismissError,
  fixedHeight = false,
  children,
}: AppShellProps) {
  const layoutTestId = fixedHeight ? 'dashboard-layout' : 'hyperliquid-layout'
  const mainStyle = fixedHeight
    ? { minHeight: 'calc(100vh - 62px)', height: 'calc(100vh - 62px)' }
    : { minHeight: 'calc(100vh - 62px)' }

  return (
    <div data-testid={layoutTestId} style={{ minHeight: '100vh', color: 'var(--color-text)', fontSize: 12, lineHeight: 1.5 }}>
      <AppHeader
        botState={botState}
        currentTime={currentTime}
        theme={theme}
        navItems={navItems}
        onThemeToggle={onThemeToggle}
      />
      <main style={mainStyle}>{children}</main>
      <GlobalOverlays
        botState={botState}
        error={error}
        showConfirm={showConfirm}
        onDismissError={onDismissError}
        onDismissConfirm={onDismissConfirm}
        onConfirmStart={onConfirmStart}
      />
    </div>
  )
}

type AppHeaderProps = {
  botState: BotState
  currentTime: string
  theme: Theme
  navItems: readonly NavItem[]
  onThemeToggle: () => void
}

function AppHeader({ botState, currentTime, theme, navItems, onThemeToggle }: AppHeaderProps) {
  return (
    <div
      data-testid="app-topbar"
      style={{
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        gap: 16,
        padding: '12px 18px',
        borderBottom: '1px solid var(--color-border)',
        background: 'color-mix(in srgb, var(--color-surface) 86%, transparent)',
        backdropFilter: 'blur(16px)',
        position: 'sticky',
        top: 0,
        zIndex: 50,
      }}
    >
      <BrandMark />
      <PrimaryNav items={navItems} />
      <HeaderControls
        botState={botState}
        currentTime={currentTime}
        theme={theme}
        onThemeToggle={onThemeToggle}
      />
    </div>
  )
}

function BrandMark() {
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
      <div
        style={{
          width: 34,
          height: 34,
          background: 'linear-gradient(135deg, var(--color-accent) 0%, var(--color-accent-2) 100%)',
          borderRadius: 10,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: 15,
          fontWeight: 900,
          color: '#ffffff',
          letterSpacing: -1,
        }}
      >
        H
      </div>
      <div>
        <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--color-text)', letterSpacing: 1.4 }}>AI TRADING BOT</div>
        <div style={{ fontSize: 10, color: 'var(--color-text-faint)', letterSpacing: 2, textTransform: 'uppercase' }}>
          Hyperliquid Terminal + Legacy Ops
        </div>
      </div>
    </div>
  )
}

type HeaderControlsProps = {
  botState: BotState
  currentTime: string
  theme: Theme
  onThemeToggle: () => void
}

function HeaderControls({ botState, currentTime, theme, onThemeToggle }: HeaderControlsProps) {
  const color = STATUS_COLOR[botState]
  const isActive = botState === 'running' || botState === 'starting'
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
      <button
        type="button"
        onClick={onThemeToggle}
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          width: 36,
          height: 36,
          borderRadius: 12,
          background: 'var(--color-surface-2)',
          color: 'var(--color-text-muted)',
          border: '1px solid var(--color-border)',
        }}
        title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
        aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
      >
        {theme === 'dark' ? '☀' : '☽'}
      </button>
      <span
        style={{
          fontSize: 13,
          color: 'var(--color-text-muted)',
          fontVariantNumeric: 'tabular-nums',
          fontFamily: 'var(--font-mono)',
        }}
      >
        {currentTime}
      </span>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 6,
          padding: '6px 12px',
          borderRadius: 999,
          background: 'var(--color-surface-2)',
          border: `1px solid ${color}`,
          fontSize: 10,
          fontWeight: 600,
          color,
          textTransform: 'uppercase',
          letterSpacing: 1,
        }}
      >
        <div
          style={{
            width: 6,
            height: 6,
            borderRadius: '50%',
            background: color,
            boxShadow: botState === 'running' ? `0 0 8px ${color}` : 'none',
            animation: isActive ? 'pulse 2s infinite' : 'none',
          }}
        />
        {botState}
      </div>
    </div>
  )
}

type GlobalOverlaysProps = {
  botState: BotState
  error: string | null
  showConfirm: boolean
  onDismissError: () => void
  onDismissConfirm: () => void
  onConfirmStart: () => Promise<void>
}

function GlobalOverlays({
  botState,
  error,
  showConfirm,
  onDismissError,
  onDismissConfirm,
  onConfirmStart,
}: GlobalOverlaysProps) {
  return (
    <>
      {error && <ErrorToast message={error} onDismiss={onDismissError} />}
      {showConfirm && (
        <ConfirmStartOverlay
          botState={botState}
          onConfirm={onConfirmStart}
          onDismiss={onDismissConfirm}
        />
      )}
    </>
  )
}

function ErrorToast({ message, onDismiss }: { message: string; onDismiss: () => void }) {
  return (
    <div
      style={{
        position: 'fixed',
        top: 16,
        right: 16,
        background: 'var(--color-danger)',
        border: '1px solid var(--color-danger)',
        borderRadius: 12,
        padding: '12px 16px',
        zIndex: 1001,
        maxWidth: 400,
        boxShadow: '0 12px 24px rgba(0,0,0,0.25)',
        color: 'var(--color-text-on-accent)',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div>
          <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 4 }}>Error</div>
          <div style={{ fontSize: 11, opacity: 0.95, lineHeight: 1.4 }}>{message}</div>
        </div>
        <button
          onClick={onDismiss}
          aria-label="Dismiss error"
          style={{
            background: 'transparent',
            border: 'none',
            cursor: 'pointer',
            fontSize: 18,
            padding: 0,
            width: 20,
            height: 20,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          ×
        </button>
      </div>
    </div>
  )
}

type ConfirmStartOverlayProps = {
  botState: BotState
  onConfirm: () => Promise<void>
  onDismiss: () => void
}

function ConfirmStartOverlay({ botState, onConfirm, onDismiss }: ConfirmStartOverlayProps) {
  const launchColor = botState === 'running' ? 'var(--color-danger)' : 'var(--color-success)'
  return (
    <div
      style={{
        position: 'fixed',
        inset: 0,
        background: 'rgba(0,0,0,0.6)',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        zIndex: 1000,
      }}
    >
      <div
        style={{
          background: 'var(--color-surface)',
          border: '1px solid var(--color-border-strong)',
          borderRadius: 18,
          padding: 24,
          minWidth: 400,
          maxWidth: 500,
        }}
      >
        <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text)', marginBottom: 12 }}>
          Launch Legacy Bot Stack?
        </h3>
        <p style={{ fontSize: 12, color: 'var(--color-text-muted)', marginBottom: 20, lineHeight: 1.6 }}>
          This will start all Docker containers and initialize the agent swarm. The bot will begin executing trades based on configured strategies and risk limits.
        </p>
        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end' }}>
          <button
            onClick={onDismiss}
            style={{
              padding: '8px 16px',
              borderRadius: 10,
              fontSize: 12,
              fontWeight: 600,
              background: 'var(--color-surface-2)',
              color: 'var(--color-text-muted)',
            }}
          >
            Cancel
          </button>
          <button
            onClick={() => void onConfirm()}
            style={{
              padding: '8px 16px',
              borderRadius: 10,
              fontSize: 12,
              fontWeight: 600,
              background: launchColor,
              color: '#ffffff',
            }}
          >
            Launch Bot
          </button>
        </div>
      </div>
    </div>
  )
}
