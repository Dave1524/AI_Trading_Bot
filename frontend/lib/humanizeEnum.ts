export function humanizeEnum(code: string): string {
  const parts = code.split('_').filter((part) => part.length > 0)
  if (parts.length === 0) return ''
  const joined = parts.map((part) => part.toLowerCase()).join(' ')
  return joined.charAt(0).toUpperCase() + joined.slice(1)
}
