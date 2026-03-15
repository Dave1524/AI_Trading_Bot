import type { HTMLAttributes } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'

import { cn } from '../../lib/utils'

const badgeVariants = cva(
  'inline-flex items-center rounded-full border px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.16em]',
  {
    variants: {
      variant: {
        neutral: 'border-[var(--color-border)] bg-[var(--color-surface-2)] text-[var(--color-text-muted)]',
        success: 'border-[var(--color-success)]/25 bg-[var(--color-success)]/12 text-[var(--color-success)]',
        warning: 'border-[var(--color-warning)]/25 bg-[var(--color-warning)]/12 text-[var(--color-warning)]',
        danger: 'border-[var(--color-danger)]/25 bg-[var(--color-danger)]/12 text-[var(--color-danger)]',
        accent: 'border-[var(--color-accent)]/25 bg-[var(--color-accent)]/12 text-[var(--color-accent)]',
        live: 'border-[var(--color-live)]/25 bg-[var(--color-live)]/12 text-[var(--color-live)]',
      },
    },
    defaultVariants: {
      variant: 'neutral',
    },
  },
)

type BadgeProps = HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>

export function Badge({ className, variant, ...props }: BadgeProps) {
  return <span className={cn(badgeVariants({ variant, className }))} {...props} />
}
