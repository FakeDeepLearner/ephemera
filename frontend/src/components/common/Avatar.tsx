import { cn } from 'cn'
import type { Recipient } from '@/lib/server/pages'

/** The first letters of an address. The address itself is always written next to it. */
function initials(email: string): string {
  const [first = '', second = ''] = email.split('@')[0].split(/[._+-]+/).filter(Boolean)
  return (second ? first[0] + second[0] : first.slice(0, 2)).toUpperCase()
}

export function Avatar({ email, isOff = false, className }: { email: string; isOff?: boolean; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex size-9 shrink-0 items-center justify-center rounded-full text-xs font-semibold transition-colors duration-500',
        isOff ? 'border border-dashed border-muted-foreground/50 bg-muted text-muted-foreground' : 'bg-primary/15 text-primary',
        className,
      )}
    >
      {initials(email)}
    </span>
  )
}

const SHOWN = 4

export function AvatarStack({ recipients, isOff }: { recipients: Recipient[]; isOff: (recipient: Recipient) => boolean }) {
  const hidden = recipients.length - SHOWN
  return (
    <span className="flex -space-x-1">
      {recipients.slice(0, SHOWN).map((recipient) => (
        <span key={recipient.recipient_id} className="rounded-full bg-card ring-2 ring-card">
          <Avatar email={recipient.destination_email} isOff={isOff(recipient)} className="size-8 text-[11px]" />
        </span>
      ))}
      {hidden > 0 && (
        <span className="z-10 inline-flex size-8 items-center justify-center rounded-full bg-secondary text-xs font-semibold ring-2 ring-card">
          +{hidden}
        </span>
      )}
    </span>
  )
}
