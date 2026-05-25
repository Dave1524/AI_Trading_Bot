import { cn } from '../../lib/utils'

export type PillTabOption<T extends string> = {
  value: T
  label: string
}

type PillTabsProps<T extends string> = {
  value: T
  onChange: (next: T) => void
  options: ReadonlyArray<PillTabOption<T>>
  size?: 'sm' | 'default'
  className?: string
}

const SIZE_CLASSES = {
  sm: 'px-2 py-0.5 text-[10px]',
  default: 'px-3 py-1 text-xs',
} as const

export function PillTabs<T extends string>({
  value,
  onChange,
  options,
  size = 'default',
  className,
}: PillTabsProps<T>) {
  return (
    <div role="group" className={cn('inline-flex items-center gap-1', className)}>
      {options.map((option) => {
        const active = option.value === value
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            onClick={() => {
              if (!active) onChange(option.value)
            }}
            className={cn(
              'inline-flex items-center justify-center rounded-md font-semibold uppercase tracking-[0.12em] transition',
              SIZE_CLASSES[size],
              active
                ? 'bg-[var(--color-accent)]/18 text-[var(--color-accent)]'
                : 'bg-transparent text-[var(--color-text-faint)] hover:text-[var(--color-text-muted)]',
            )}
          >
            {option.label}
          </button>
        )
      })}
    </div>
  )
}
