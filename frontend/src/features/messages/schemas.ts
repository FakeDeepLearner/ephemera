import { z } from 'zod'
import { dateTime, pageSchema, recipientSchema } from '@/lib/server/pages'

// Mirrors backend/src/emailmessages/serializers.py. Only the fields the pages use.
export const messageSchema = z.object({
  message_id: z.uuid(),
  title: z.string(),
  created_at: dateTime,
  expires_at: dateTime,
  revoked: z.boolean(),
  recipients: z.array(recipientSchema),
})
export type Message = z.infer<typeof messageSchema>

export const messagePageSchema = pageSchema(messageSchema)

export const messageDetailSchema = z.object({ message: messageSchema })

export const messageContentSchema = z.object({ title: z.string(), content: z.string() })
