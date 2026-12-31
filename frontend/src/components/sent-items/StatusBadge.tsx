import { cn } from 'cn'
import type { AccessState } from '@/lib/access/access-state'

// Solid backgrounds, because the badge can lie on the light of a card.
const STYLES: Record<AccessState['kind'], { pill: string; dot: string }> = {
  active: { pill: 'bg-[color-mix(in_oklab,var(--primary)_14%,var(--card))] text-primary', dot: 'bg-primary' },
  partial: { pill: 'bg-[color-mix(in_oklab,var(--primary)_14%,var(--card))] text-primary', dot: 'border-2 border-primary' },
  revoked: { pill: 'bg-secondary text-secondary-foreground', dot: 'bg-foreground/60' },
  expired: { pill: 'bg-secondary text-muted-foreground', dot: 'border border-muted-foreground' },
  unsent: { pill: 'border border-dashed border-input bg-card text-muted-foreground', dot: 'bg-muted-foreground/50' },
}

export function StatusBadge({ state }: { state: AccessState }) {
  const { pill, dot } = STYLES[state.kind]
  return (
    <span className={cn('inline-flex w-fit items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium whitespace-nowrap', pill)}>
      <span className={cn('size-2 rounded-full', dot)} />
      {state.label}
    </span>
  )
}
