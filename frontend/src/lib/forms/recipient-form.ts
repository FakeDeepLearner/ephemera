import { z } from 'zod'
import { isPast } from '@/lib/format'

/** What the forms for a new message and a new transfer have in common. */
export const sendingFields = {
  recipients: z
    .array(z.object({ destination_email: z.email('Enter a valid email address.') }))
    .min(1)
    .superRefine((recipients, context) => {
      const seen = new Set<string>()
      recipients.forEach(({ destination_email }, index) => {
        const address = destination_email.toLowerCase()
        if (address && seen.has(address)) {
          context.addIssue({
            code: 'custom',
            path: [index, 'destination_email'],
            message: 'Each email address can only be added once.',
          })
        }
        seen.add(address)
      })
    }),
  /** From a datetime-local input, which has no time zone. Empty means Django's 24 hours. */
  expires_at: z.string().refine((value) => !value || !isPast(value), 'The expiry date must be in the future.'),
}

export interface SendingValues {
  recipients: { destination_email: string }[]
  expires_at: string
}

export const emptySending: SendingValues = { recipients: [{ destination_email: '' }], expires_at: '' }

/** Undefined leaves the field out of the request. */
export const toExpiry = (value: string) => (value ? new Date(value).toISOString() : undefined)

/** Counted from now, in the format of a datetime-local input. */
export function inputDateIn(hours: number): string {
  const date = new Date(Date.now() + hours * 3_600_000)
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16)
}

export const HALF_DATE = 'Enter both a date and a time, or leave it empty.'

/** A date without a time counts as empty for the browser, and would silently mean 24 hours. */
export const hasHalfDate = (form: HTMLFormElement) =>
  !!form.querySelector<HTMLInputElement>('input[name="expires_at"]')?.validity.badInput
