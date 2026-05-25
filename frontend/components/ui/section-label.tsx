import type { HTMLAttributes } from 'react'

import { cn } from '../../lib/utils'

type SectionLabelElement = 'span' | 'div' | 'h2' | 'h3' | 'h4' | 'p'
type SectionLabelProps = HTMLAttributes<HTMLElement> & { as?: SectionLabelElement }

export function SectionLabel({ className, as: Tag = 'span', ...props }: SectionLabelProps) {
  return (
    <Tag
      className={cn(
        'text-[11px] font-semibold uppercase tracking-[0.22em] text-[var(--color-text-faint)]',
        className,
      )}
      {...props}
    />
  )
}
