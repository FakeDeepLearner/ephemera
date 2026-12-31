import type { CSSProperties } from 'react'

const STRIPS = 9

/**
 * Light falling through the strips of the logo, behind the content of a card. `share` is how much
 * gets through, from 0 to 1. They close from the left, like the veil. Goes inside a
 * `relative overflow-hidden` element.
 */
export function Shafts({ share }: { share: number }) {
  const closed = STRIPS - Math.round(share * STRIPS)
  return (
    <span aria-hidden="true" className="shafts">
      {Array.from({ length: STRIPS }, (_, index) => (
        <span key={index} data-lit={index >= closed} style={{ '--i': index, '--share': 1 - index / STRIPS } as CSSProperties} />
      ))}
    </span>
  )
}
