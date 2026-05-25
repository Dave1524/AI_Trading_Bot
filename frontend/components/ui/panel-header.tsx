import type { ReactNode } from 'react'

import { cn } from '../../lib/utils'
import { SectionLabel } from './section-label'

type PanelHeaderProps = {
  title: string
  right?: ReactNode
  subtitle?: string
  className?: string
}

export function PanelHeader({ title, right, subtitle, className }: PanelHeaderProps) {
  return (
    <div
      className={cn(
        'flex items-center justify-between border-b border-[var(--color-border)] px-4 py-3',
        className,
      )}
    >
      <div className="flex items-baseline gap-3">
        <SectionLabel>{title}</SectionLabel>
        {subtitle && (
          <span className="text-[10px] uppercase tracking-[0.14em] text-[var(--color-text-faint)]">
            {subtitle}
          </span>
        )}
      </div>
      {right && <div className="flex items-center gap-2">{right}</div>}
    </div>
  )
}
