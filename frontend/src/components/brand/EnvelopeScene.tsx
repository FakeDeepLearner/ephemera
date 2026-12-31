import { useId } from 'react'
import { cn } from 'cn'

/** A large envelope. `sending` plays once: the letter slides in, the flap closes, the strips pass. */
export function EnvelopeScene({ sending = false, className }: { sending?: boolean; className?: string }) {
  const id = useId()
  return (
    <svg viewBox="0 0 240 190" aria-hidden="true" data-sending={sending} className={cn('envelope w-60 text-primary', className)}>
      <defs>
        <clipPath id={`${id}body`}><rect x="20" y="60" width="200" height="120" rx="16" /></clipPath>
      </defs>
      <ellipse cx="120" cy="184" rx="86" ry="5" fill="currentColor" opacity=".12" />
      <rect x="20" y="60" width="200" height="120" rx="16" className="fill-envelope-back" />
      <g className="envelope-letter">
        <rect x="42" y="28" width="156" height="106" rx="8" className="fill-card stroke-border" />
        <path d="M60 52h70M60 68h112M60 84h96" stroke="currentColor" strokeWidth="6" strokeLinecap="round" opacity=".28" />
      </g>
      <g clipPath={`url(#${id}body)`}>
        <path d="M20 60 120 122 220 60V180H20Z" fill="currentColor" />
        <g className="envelope-strips fill-background">
          {[150, 168, 184, 198, 210].map((x, index) => (
            <rect key={x} x={x} y="56" width={3 + index} height="130" opacity={0.35 + index * 0.13} />
          ))}
        </g>
      </g>
      <path d="M28 63H212L128 126a14 14 0 0 1-16 0Z" className="envelope-flap fill-envelope-flap stroke-background" strokeWidth="3" strokeLinejoin="round" />
    </svg>
  )
}
