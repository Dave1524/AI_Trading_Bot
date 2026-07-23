import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { z } from 'zod'

import { apiGet } from './client'

const schema = z.object({ count: z.number() })

function mockFetch(body: unknown, ok = true, status = 200) {
  return vi.fn().mockResolvedValue({
    ok,
    status,
    json: vi.fn().mockResolvedValue(body),
    text: vi.fn().mockResolvedValue(typeof body === 'string' ? body : JSON.stringify(body)),
  })
}

describe('apiGet', () => {
  const originalFetch = globalThis.fetch

  beforeEach(() => {
    vi.restoreAllMocks()
  })

  afterEach(() => {
    globalThis.fetch = originalFetch
  })

  it('returns parsed payload when the response matches the schema', async () => {
    globalThis.fetch = mockFetch({ count: 7 }) as unknown as typeof fetch

    const result = await apiGet('/widget', schema)

    expect(result).toEqual({ count: 7 })
    // apiGet forwards an auth header bag (empty when no token is set in the store).
    expect(globalThis.fetch).toHaveBeenCalledWith('/api/widget', { headers: {} })
  })

  it('uses VITE_API_BASE_URL when configured', async () => {
    vi.resetModules()
    vi.stubEnv('VITE_API_BASE_URL', 'https://engine.example.com/api')
    globalThis.fetch = mockFetch({ count: 7 }) as unknown as typeof fetch
    const { apiGet: configuredApiGet } = await import('./client')

    const result = await configuredApiGet('/widget', schema)

    expect(result).toEqual({ count: 7 })
    expect(globalThis.fetch).toHaveBeenCalledWith('https://engine.example.com/api/widget', {
      headers: {},
    })
    vi.unstubAllEnvs()
  })

  it('throws a shape-mismatch error when the response violates the schema', async () => {
    globalThis.fetch = mockFetch({ count: 'oops' }) as unknown as typeof fetch

    await expect(apiGet('/widget', schema)).rejects.toThrow(/shape mismatch at \/widget/)
  })

  it('throws an API error containing the status when the response is not ok', async () => {
    globalThis.fetch = mockFetch('boom', false, 500) as unknown as typeof fetch

    await expect(apiGet('/widget', schema)).rejects.toThrow(/API error: 500/)
  })

  it('returns the raw payload untouched when no schema is provided', async () => {
    globalThis.fetch = mockFetch({ anything: true }) as unknown as typeof fetch

    const result = await apiGet<{ anything: boolean }>('/widget')

    expect(result).toEqual({ anything: true })
  })
})
