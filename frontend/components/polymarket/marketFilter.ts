export type Filter = 'All' | 'BTC' | 'ETH' | 'SOL'

export const FILTER_OPTIONS: ReadonlyArray<{ value: Filter; label: string }> = [
  { value: 'All', label: 'All' },
  { value: 'BTC', label: 'BTC' },
  { value: 'ETH', label: 'ETH' },
  { value: 'SOL', label: 'SOL' },
]

const ASSET_KEYWORDS: Record<Filter, readonly string[]> = {
  All: [],
  BTC: ['BITCOIN', 'BTC'],
  ETH: ['ETHEREUM', 'ETH'],
  SOL: ['SOLANA', 'SOL'],
}

export function matchesFilter(
  market: string,
  slug: string | undefined,
  filter: Filter,
  search: string,
): boolean {
  const text = market.toUpperCase()
  const slugUpper = (slug ?? '').toUpperCase()
  const keywords = ASSET_KEYWORDS[filter]
  if (keywords.length > 0 && !keywords.some((k) => text.includes(k) || slugUpper.includes(k))) {
    return false
  }
  const q = search.trim().toUpperCase()
  if (q && !text.includes(q) && !slugUpper.includes(q)) return false
  return true
}
