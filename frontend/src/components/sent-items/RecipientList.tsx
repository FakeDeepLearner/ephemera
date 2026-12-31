import { useState } from 'react'
import { cn } from 'cn'
import { useQuery, type UseQueryOptions } from '@tanstack/react-query'
import { Button } from '@/components/ui/button'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { formatDateTime, isPast } from '@/lib/format'
import { TIMESPANS, type Timespan } from '@/lib/server/pages'
import type { Access, Sent } from '@/lib/access/use-access'
import type { Question } from './AccessDialog'
import { Avatar } from '@/components/common/Avatar'

// eslint-disable-next-line @typescript-eslint/no-explicit-any -- each feature has its own query keys
export type CountQuery = (recipientId: string, timespan: Timespan) => UseQueryOptions<{ usage_count: number }, Error, { usage_count: number }, any>

/** Who a message or transfer went to, with how often each of them opened it. */
export function RecipientList({ item, noun, access, countQuery, countNoun, isDeleting, onAsk }: {
  item: Sent
  noun: string
  access: Access
  countQuery: CountQuery
  countNoun: 'view' | 'download'
  isDeleting: boolean
  onAsk: (question: Question) => void
}) {
  const [timespan, setTimespan] = useState<Timespan>('Last 24 Hours')
  const isWholeRevoked = access.isRevoked(item)
  const canChange = !isPast(item.expiresAt) && !isWholeRevoked
  function statusOf(isRevoked: boolean): string {
    if (isPast(item.expiresAt)) return 'Access expired'
    if (isRevoked) return 'Access revoked'
    if (isWholeRevoked) return `Revoked with the ${noun}`
    return item.isSent ? 'Has access' : 'Gets access once it is sent'
  }
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-medium">Recipients</h3>
        <Select value={timespan} onValueChange={(value) => setTimespan(value as Timespan)}>
          <SelectTrigger size="sm" aria-label={`Count ${countNoun}s in the`}><SelectValue /></SelectTrigger>
          <SelectContent>
            {TIMESPANS.map((value) => <SelectItem key={value} value={value}>{value}</SelectItem>)}
          </SelectContent>
        </Select>
      </div>
      {isWholeRevoked && !isPast(item.expiresAt) && (
        <p className="rounded-md bg-secondary p-3 text-sm">
          The whole {noun} is revoked, so nobody can open it. Restore it to change single recipients.
        </p>
      )}
      {item.recipients.length === 0 && <p className="text-sm text-muted-foreground">There are no recipients left.</p>}
      <ul className="space-y-2">
        {item.recipients.map((recipient) => {
          const { recipient_id: id, destination_email: email, password_created_at: requestedAt } = recipient
          const isRevoked = access.isRecipientRevoked(id)
          const action = isRevoked ? 'restore' : 'revoke'
          const label = isRevoked ? 'Restore' : 'Revoke'
          return (
            <li key={id} className="surface flex gap-3 rounded-xl p-4 text-sm">
              <Avatar email={email} isOff={isRevoked || isWholeRevoked} />
              <div className="min-w-0 flex-1 space-y-2">
                <div>
                  <p className="font-medium break-words">{email}</p>
                  <p className="text-muted-foreground">
                    {statusOf(isRevoked)}
                    {' · '}
                    <Count query={countQuery(id, timespan)} noun={countNoun} />
                  </p>
                  <p className="text-muted-foreground">
                    {requestedAt ? `Asked for the password ${formatDateTime(requestedAt)}` : "Hasn't asked for the password yet"}
                  </p>
                </div>
                <div className="flex gap-1">
                  {canChange && (
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={access.isBusy(item)}
                      aria-label={`${label} ${email}`}
                      onClick={() => onAsk({ action, item, recipient })}
                    >
                      {label}
                    </Button>
                  )}
                  <Button
                    variant="ghost"
                    size="sm"
                    className={cn('text-destructive hover:text-destructive', !canChange && '-ml-3')}
                    disabled={isDeleting}
                    aria-label={`Delete ${email}`}
                    onClick={() => onAsk({ action: 'delete', item, recipient })}
                  >
                    Delete
                  </Button>
                </div>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function Count({ query, noun }: { query: ReturnType<CountQuery>; noun: string }) {
  const { data, isError } = useQuery(query)
  if (isError) return <>{noun}s unknown</>
  if (!data) return <>…</>
  return <>{data.usage_count === 1 ? `1 ${noun}` : `${data.usage_count} ${noun}s`}</>
}
