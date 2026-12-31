import { z } from 'zod'

/** Django's answer for a list that comes in pages. */
export function pageSchema<T extends z.ZodType>(item: T) {
  return z.object({
    count: z.number(),
    next: z.string().nullable(),
    previous: z.string().nullable(),
    results: z.array(item),
  })
}

/** The numbers above a list. Each has a filter of the same name. */
export const overviewSchema = z.object({
  active: z.number(),
  expiring_soon: z.number(),
  never_opened: z.number(),
  opened_recently: z.number(),
})
export type Overview = z.infer<typeof overviewSchema>

export const dateTime = z.iso.datetime({ offset: true })

/** The same for messages and transfers. */
export const recipientSchema = z.object({
  recipient_id: z.uuid(),
  destination_email: z.string(),
  password_created_at: dateTime.nullable(),
  revoked: z.boolean(),
})
export type Recipient = z.infer<typeof recipientSchema>

export const TIMESPANS = ['Last Hour', 'Last 12 Hours', 'Last 24 Hours'] as const
export type Timespan = (typeof TIMESPANS)[number]
export const usageSchema = z.object({ usage_count: z.number() })
