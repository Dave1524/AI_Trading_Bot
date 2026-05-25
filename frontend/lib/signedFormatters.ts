function formatAbs(value: number, digits: number): string {
  return Math.abs(value).toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })
}

export function formatSignedUsd(value: number): string {
  const sign = value >= 0 ? '+' : '-'
  return `${sign}$${formatAbs(value, 2)}`
}

export function formatSignedPct(value: number, digits = 2): string {
  const sign = value >= 0 ? '+' : '-'
  return `${sign}${formatAbs(value, digits)}%`
}
