import { useEffect, useId, useRef, useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'

type NavItem = { to: string; label: string }

type PrimaryNavProps = {
  items: readonly NavItem[]
}

export function PrimaryNav({ items }: PrimaryNavProps) {
  const [openSince, setOpenSince] = useState<string | null>(null)
  const panelId = useId()
  const panelRef = useRef<HTMLDivElement | null>(null)
  const location = useLocation()
  const open = openSince === location.pathname

  useEffect(() => {
    if (!open) return
    const firstLink = panelRef.current?.querySelector('a')
    if (firstLink instanceof HTMLElement) {
      firstLink.focus()
    }
  }, [open])

  function toggleDisclosure() {
    setOpenSince((current) => (current ? null : location.pathname))
  }

  return (
    <div className="primary-nav">
      <nav aria-label="Primary" className="primary-nav__inline">
        {items.map((item) => (
          <NavLink key={item.to} to={item.to} className="primary-nav__link">
            {item.label}
          </NavLink>
        ))}
      </nav>
      <button
        type="button"
        className="primary-nav__toggle"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={open ? 'Close navigation' : 'Open navigation'}
        onClick={toggleDisclosure}
      >
        <span aria-hidden="true">{open ? '✕' : '☰'}</span>
      </button>
      {open && (
        <div
          ref={panelRef}
          id={panelId}
          data-testid="primary-nav-mobile-panel"
          className="primary-nav__panel"
        >
          <nav aria-label="Primary mobile" className="primary-nav__panel-list">
            {items.map((item) => (
              <NavLink key={item.to} to={item.to} className="primary-nav__panel-link">
                {item.label}
              </NavLink>
            ))}
          </nav>
        </div>
      )}
    </div>
  )
}
