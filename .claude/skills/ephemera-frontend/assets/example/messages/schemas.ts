import { z } from 'zod'

// Mirrors backend/src/emailmessages/serializers.py. Only the fields the pages use.
export const messageSchema = z.object({
  message_id: z.uuid(),
  title: z.string(),
  created_at: z.iso.datetime({ offset: true }),
  revoked: z.boolean(),
  recipients: z.array(
    z.object({
      recipient_id: z.uuid(),
      destination_email: z.string(),
      is_password_protected: z.boolean(),
      revoked: z.boolean(),
    }),
  ),
})
export type Message = z.infer<typeof messageSchema>

export const messagePageSchema = z.object({
  count: z.number(),
  next: z.string().nullable(),
  previous: z.string().nullable(),
  results: z.array(messageSchema),
})
