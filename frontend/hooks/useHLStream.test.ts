import { renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as api from '../api/hyperliquid'
import * as stores from '../stores/hyperliquid'
import type { HLSnapshotResponse } from '../schemas/hyperliquid'
import { useHLStream } from './useHLStream'

type FakeStream = {
  onopen: (() => void) | null
  onerror: (() => void) | null
  close: ReturnType<typeof vi.fn>
}

let _fakeStream: FakeStream
let _capturedSnapshotHandler: ((snapshot: HLSnapshotResponse) => void) | null

vi.mock('../api/hyperliquid', () => ({
  createHLStream: vi.fn(),
}))

vi.mock('../stores/hyperliquid', () => {
  const state = { connection: 'idle' as string }
  const setConnection = vi.fn((next: string) => {
    state.connection = next
  })
  return {
    applyHyperliquidSnapshot: vi.fn(),
    useSessionStore: {
      getState: () => ({ connection: state.connection, setConnection }),
    },
    __setConnectionMock: setConnection,
    __setConnectionState: (next: string) => {
      state.connection = next
    },
  }
})

function _setConnectionMock(): ReturnType<typeof vi.fn> {
  return (stores as unknown as { __setConnectionMock: ReturnType<typeof vi.fn> }).__setConnectionMock
}

function _setConnectionState(next: string): void {
  ;(stores as unknown as { __setConnectionState: (next: string) => void }).__setConnectionState(next)
}

describe('useHLStream', () => {
  beforeEach(() => {
    _capturedSnapshotHandler = null
    _fakeStream = { onopen: null, onerror: null, close: vi.fn() }
    vi.mocked(api.createHLStream).mockImplementation((_symbol, onSnapshot) => {
      _capturedSnapshotHandler = onSnapshot
      return _fakeStream as unknown as EventSource
    })
    vi.mocked(stores.applyHyperliquidSnapshot).mockReset()
    _setConnectionMock().mockClear()
    _setConnectionState('idle')
  })

  it('subscribes with the selected symbol', () => {
    renderHook(() => useHLStream('ETH'))
    expect(api.createHLStream).toHaveBeenCalledWith('ETH', expect.any(Function))
  })

  it('snapshot handler applies snapshot and sets connection=live', () => {
    renderHook(() => useHLStream('BTC'))
    const snapshot = { symbol: 'BTC' } as unknown as HLSnapshotResponse
    _capturedSnapshotHandler?.(snapshot)
    expect(stores.applyHyperliquidSnapshot).toHaveBeenCalledWith(snapshot)
    expect(_setConnectionMock()).toHaveBeenCalledWith('live')
  })

  it('onerror escalates to reconnecting when previously live', () => {
    renderHook(() => useHLStream('BTC'))
    _setConnectionState('live')
    _fakeStream.onerror?.()
    expect(_setConnectionMock()).toHaveBeenLastCalledWith('reconnecting')
  })

  it('onerror escalates to error when not previously live', () => {
    renderHook(() => useHLStream('BTC'))
    _setConnectionState('connecting')
    _fakeStream.onerror?.()
    expect(_setConnectionMock()).toHaveBeenLastCalledWith('error')
  })

  it('closes the source on unmount', () => {
    const { unmount } = renderHook(() => useHLStream('BTC'))
    unmount()
    expect(_fakeStream.close).toHaveBeenCalled()
  })
})
