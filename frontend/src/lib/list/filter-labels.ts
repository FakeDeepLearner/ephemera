import type { Filter } from './list-view'
import type { Noun } from '@/lib/access/use-access'

const LABELS: Record<Filter, string> = {
  active: 'Active',
  expiring_soon: 'Expiring in 48 hours',
  never_opened: 'Never opened',
  opened_recently: 'Opened in the last 7 days',
  revoked: 'Revoked',
  expired: 'Expired',
  unsent: 'Not sent',
}
// Django counts the downloads of a transfer, and not the visits to its page.
const TRANSFER_LABELS: Record<Filter, string> = {
  ...LABELS,
  never_opened: 'Never downloaded',
  opened_recently: 'Downloaded in the last 7 days',
}

export const filterLabel = (filter: Filter, noun: Noun) =>
  (noun === 'transfer' ? TRANSFER_LABELS : LABELS)[filter]
