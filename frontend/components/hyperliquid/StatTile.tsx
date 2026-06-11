type Tone = 'neutral' | 'success' | 'danger' | 'accent'

type StatTileProps = {
  label: string
  value: string
  tone?: Tone
  sublabel?: string
}

const _TONE_CLASS: Record<Tone, string> = {
  neutral: 'text-[var(--color-text)]',
  success: 'text-[var(--color-success)]',
  danger: 'text-[var(--color-danger)]',
  accent: 'text-[var(--color-accent)]',
}

export function StatTile({ label, value, tone = 'neutral', sublabel }: StatTileProps) {
  return (
    <div className="rounded-xl border border-[var(--color-border)] bg-[var(--color-surface)]/70 px-3 py-1.5">
      <div className="mb-0.5 text-[10px] uppercase tracking-[0.18em] text-[var(--color-text-faint)]">{label}</div>
      <div className={`font-mono text-sm font-semibold whitespace-nowrap ${_TONE_CLASS[tone]}`}>{value}</div>
      {sublabel && (
        <div className="mt-0.5 text-[10px] uppercase tracking-[0.14em] text-[var(--color-text-faint)]">{sublabel}</div>
      )}
    </div>
  )
}
