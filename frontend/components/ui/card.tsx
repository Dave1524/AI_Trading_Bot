import type { HTMLAttributes } from 'react'

import { cn } from '../../lib/utils'

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('terminal-panel rounded-2xl', className)} {...props} />
}

export function CardHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('flex items-center justify-between border-b border-[var(--color-border)] px-4 py-3', className)} {...props} />
}

type CardTitleElement = 'h1' | 'h2' | 'h3' | 'h4' | 'p'
type CardTitleProps = HTMLAttributes<HTMLElement> & { as?: CardTitleElement }

export function CardTitle({ className, as: Tag = 'h2', ...props }: CardTitleProps) {
  return (
    <Tag
      className={cn('text-[11px] font-semibold uppercase tracking-[0.22em] text-[var(--color-text-faint)]', className)}
      {...props}
    />
  )
}

export function CardContent({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn('p-4', className)} {...props} />
}
