import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { HLOrderBook } from '../../schemas/hyperliquid'
import { OrderBookPanel } from './OrderBookPanel'

const _book: HLOrderBook = {
  bids: [{ price: 100, size: 1.2345, total: 1.2345 }],
  asks: [{ price: 101, size: 0.5, total: 0.5 }],
  spread: 1,
  spreadBps: 5.5,
  lastUpdated: 1,
}

describe('OrderBookPanel', () => {
  it('renders the spread bps badge when orderBook has spreadBps', () => {
    render(<OrderBookPanel orderBook={_book} />)
    expect(screen.getByText('5.50 bps')).toBeInTheDocument()
  })

  it('renders the spread tile value', () => {
    render(<OrderBookPanel orderBook={_book} />)
    expect(screen.getByText('$1.00')).toBeInTheDocument()
  })

  it('renders bid and ask prices', () => {
    render(<OrderBookPanel orderBook={_book} />)
    expect(screen.getByText('100.00')).toBeInTheDocument()
    expect(screen.getByText('101.00')).toBeInTheDocument()
  })

  it('shows "No book" badge when orderBook is null', () => {
    render(<OrderBookPanel orderBook={null} />)
    expect(screen.getByText('No book')).toBeInTheDocument()
  })

  it('renders the em-dash spread when orderBook is null', () => {
    render(<OrderBookPanel orderBook={null} />)
    expect(screen.getByText('—')).toBeInTheDocument()
  })
})
