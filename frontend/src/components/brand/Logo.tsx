import { useId } from 'react'
import { cn } from 'cn'

/** An envelope that fades away in strips. public/favicon.svg is a simpler drawing of it,
    because the thin strips blur together at the size of a tab icon. */
export function LogoMark({ className }: { className?: string }) {
  const id = useId()
  return (
    <svg viewBox="4 4 40 40" aria-hidden="true" className={cn('size-7', className)}>
      <clipPath id={`${id}envelope`}>
        <rect x="4" y="9" width="40" height="30" rx="6" />
      </clipPath>
      <mask id={`${id}flap`}>
        <rect width="48" height="48" fill="#fff" />
        <path d="M4 12.5 21.2 26a4.5 4.5 0 0 0 5.6 0L44 12.5" fill="none" stroke="#000" strokeWidth="3" />
      </mask>
      <g clipPath={`url(#${id}envelope)`} mask={`url(#${id}flap)`} className="fill-primary">
        <rect x="4" width="22" height="48" />
        <rect x="28" width="6" height="48" opacity=".8" />
        <rect x="36" width="4" height="48" opacity=".55" />
        <rect x="42" width="2" height="48" opacity=".35" />
      </g>
    </svg>
  )
}

export function Logo({ className }: { className?: string }) {
  return (
    <span className={cn('inline-flex items-center gap-2 text-lg font-semibold tracking-tight', className)}>
      <LogoMark />
      Veilpost
    </span>
  )
}
