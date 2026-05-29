import { describe, expect, it } from 'vitest'

import { matchesFilter } from './marketFilter'

describe('matchesFilter', () => {
  it('matches everything when filter is All and search is empty', () => {
    expect(matchesFilter('Will ETH hit $5k?', 'will-eth-hit-5k', 'All', '')).toBe(true)
  })

  it('keeps a market when its name contains the asset keyword', () => {
    expect(matchesFilter('Bitcoin above 70k', undefined, 'BTC', '')).toBe(true)
  })

  it('keeps a market when its slug contains the asset keyword', () => {
    expect(matchesFilter('Some market', 'btc-up-or-down', 'BTC', '')).toBe(true)
  })

  it('rejects a market that lacks the asset keyword in name and slug', () => {
    expect(matchesFilter('Ethereum rally', 'eth-rally', 'BTC', '')).toBe(false)
  })

  it('applies the search term case-insensitively against name', () => {
    expect(matchesFilter('Solana flips', 'solana-flips', 'All', 'solana')).toBe(true)
    expect(matchesFilter('Solana flips', 'solana-flips', 'All', 'dogecoin')).toBe(false)
  })

  it('combines asset keyword and search term (both must match)', () => {
    expect(matchesFilter('Bitcoin dominance', 'bitcoin-dom', 'BTC', 'dominance')).toBe(true)
    expect(matchesFilter('Bitcoin dominance', 'bitcoin-dom', 'BTC', 'altseason')).toBe(false)
  })
})
