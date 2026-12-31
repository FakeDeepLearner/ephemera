import type { CSSProperties } from 'react'
import { cn } from 'cn'

/**
 * The strips of the logo, drawn over whatever is behind them. They close from the left, and
 * thin out to the right. `lifting` opens them once, for the moment something is revealed.
 * Goes inside a `relative overflow-hidden` element.
 */
export function Veil({ closed = false, lifting = false, scrubbed = false, dark = false, strips = 10, className }: {
  closed?: boolean
  lifting?: boolean
  /** Closes as far as the CSS variable --seal says, from 0 to 1. */
  scrubbed?: boolean
  /** Without its light, for something that was revoked. */
  dark?: boolean
  strips?: number
  className?: string
}) {
  return (
    <span aria-hidden="true" data-closed={closed} data-lifting={lifting} data-scrubbed={scrubbed} data-dark={dark} className={cn('veil', className)}>
      {Array.from({ length: strips }, (_, index) => (
        <span key={index} style={{ '--i': index, '--share': 1 - index / strips } as CSSProperties} />
      ))}
    </span>
  )
}
