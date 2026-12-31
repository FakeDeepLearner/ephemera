import { isPast } from '@/lib/format'
import type { Access, Sent } from './use-access'

export interface AccessState {
  kind: 'active' | 'partial' | 'revoked' | 'expired' | 'unsent'
  label: string
  /** What can be changed about it. Nothing once it has expired. */
  action: 'revoke' | 'restore' | null
}

export function accessState(item: Sent, access: Access): AccessState {
  const isWhole = access.isRevoked(item)
  const total = item.recipients.length
  const revoked = item.recipients.filter((r) => access.isRecipientRevoked(r.recipient_id)).length
  // Expired comes first: revoking or restoring makes no difference after that.
  if (isPast(item.expiresAt)) return { kind: 'expired', label: 'Expired', action: null }
  if (isWhole || (total > 0 && revoked === total)) return { kind: 'revoked', label: 'Revoked', action: 'restore' }
  // Nobody can open it yet, so there's nothing to revoke.
  if (!item.isSent) return { kind: 'unsent', label: 'Not sent', action: null }
  if (revoked > 0) return { kind: 'partial', label: `${revoked} of ${total} revoked`, action: 'revoke' }
  return { kind: 'active', label: 'Active', action: 'revoke' }
}
