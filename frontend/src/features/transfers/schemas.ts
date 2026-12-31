import { z } from 'zod'
import { dateTime, pageSchema, recipientSchema } from '@/lib/server/pages'

// Mirrors backend/src/transfers/serializers.py. Only the fields the pages use.
export const storedFileSchema = z.object({
  file_id: z.uuid(),
  file_name: z.string(),
  file_size: z.number(),
  /** Null until the upload was confirmed. Recipients don't see the file before that. */
  uploaded_at: dateTime.nullable(),
})
export type StoredFile = z.infer<typeof storedFileSchema>

export const transferSchema = z.object({
  transfer_id: z.uuid(),
  created_at: dateTime,
  expires_at: dateTime,
  /** Null until the first files have arrived and the recipients were emailed. */
  sent_at: dateTime.nullable(),
  revoked: z.boolean(),
  recipients: z.array(recipientSchema),
  files: z.array(storedFileSchema),
})
export type Transfer = z.infer<typeof transferSchema>

export const transferPageSchema = pageSchema(transferSchema)

export const transferDetailSchema = z.object({ transfer: transferSchema })

export const uploadsSchema = z.object({
  transfer: transferSchema,
  // In the same order as the files in the request.
  uploads: z.array(z.object({ file_id: z.uuid(), upload_url: z.string() })),
})

export const openedTransferSchema = z.object({
  expires_at: dateTime,
  files: z.array(storedFileSchema.omit({ uploaded_at: true })),
})
export type OpenedTransfer = z.infer<typeof openedTransferSchema>

export const downloadLinkSchema = z.object({ download_url: z.string() })
