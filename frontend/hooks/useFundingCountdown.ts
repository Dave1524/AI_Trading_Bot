import { useEffect, useState } from 'react'

export function useFundingCountdown(): string {
  const [countdown, setCountdown] = useState('')
  useEffect(() => {
    const tick = () => setCountdown(_formatRemainingThisHour(new Date()))
    tick()
    const id = setInterval(tick, 1000)
    return () => clearInterval(id)
  }, [])
  return countdown
}

function _formatRemainingThisHour(now: Date): string {
  const secsLeft = (59 - now.getMinutes()) * 60 + (59 - now.getSeconds())
  const mm = String(Math.floor(secsLeft / 60)).padStart(2, '0')
  const ss = String(secsLeft % 60).padStart(2, '0')
  return `${mm}:${ss}`
}
