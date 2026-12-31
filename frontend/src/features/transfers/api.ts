import { keepPreviousData, queryOptions } from '@tanstack/react-query'
import { z } from 'zod'
import { api } from '@/lib/server/api'
import { listParams, type ListView } from '@/lib/list/list-view'
import { overviewSchema, usageSchema, type Timespan } from '@/lib/server/pages'
import {
  downloadLinkSchema, openedTransferSchema, transferDetailSchema, transferPageSchema, transferSchema, uploadsSchema,
} from './schemas'

const BASE = '/api/transfers/'

export const transferKeys = { all: ['transfers'] as const }

// For the sender

export const transferListQuery = (view: ListView) =>
  queryOptions({
    queryKey: [...transferKeys.all, 'list', view],
    queryFn: ({ signal }) => api(`${BASE}list/?${listParams(view)}`, { schema: transferPageSchema, signal }),
    placeholderData: keepPreviousData,
  })

export const transferOverviewQuery = queryOptions({
  queryKey: [...transferKeys.all, 'overview'],
  queryFn: ({ signal }) => api(`${BASE}overview/`, { schema: overviewSchema, signal }),
})

export const getTransfer = (id: string, signal?: AbortSignal) =>
  api(`${BASE}${id}/`, { schema: transferDetailSchema, signal })
export const transferDetailQuery = (id: string) =>
  queryOptions({
    queryKey: [...transferKeys.all, 'detail', id],
    queryFn: ({ signal }) => getTransfer(id, signal),
  })

export const downloadCountQuery = (recipientId: string, timespan: Timespan) =>
  queryOptions({
    queryKey: [...transferKeys.all, 'downloads', recipientId, timespan],
    queryFn: ({ signal }) =>
      api(`${BASE}recipients/${recipientId}/statistics/?${new URLSearchParams({ timespan })}`, {
        schema: usageSchema,
        signal,
      }),
  })

const describe = (files: File[]) => files.map((file) => ({ file_name: file.name, file_size: file.size }))

export const createTransfer = ({ files, ...rest }: {
  files: File[]
  expires_at?: string
  recipients: { destination_email: string }[]
}) => api(`${BASE}create/`, { method: 'POST', body: { ...rest, files: describe(files) }, schema: uploadsSchema })
export const addFiles = (id: string, files: File[]) =>
  api(`${BASE}${id}/files/add/`, { method: 'POST', body: { files: describe(files) }, schema: uploadsSchema })
export const completeTransfer = (id: string, notifyRecipients: boolean) =>
  api(`${BASE}${id}/complete/`, {
    method: 'POST',
    body: { notify_recipients: notifyRecipients },
    schema: transferSchema,
  })
// Also for a single one: this sets the state, while <id>/revoke/ flips whatever is stored.
export const setTransfersRevoked = (ids: string[], revoked: boolean, keepalive: boolean) =>
  api(`${BASE}bulk/revoke/`, { method: 'PATCH', body: { ids, revoked }, keepalive })
export const toggleRecipientRevoked = (id: string, keepalive: boolean) =>
  api(`${BASE}recipients/${id}/revoke/`, { method: 'PATCH', keepalive })
export const deleteTransfers = (ids: string[]) => api(`${BASE}bulk/delete/`, { method: 'POST', body: { ids } })
// For a cancelled upload.
export const deleteTransfer = (id: string) => api(`${BASE}${id}/delete/`, { method: 'DELETE' })
export const deleteRecipient = (id: string) => api(`${BASE}recipients/${id}/delete/`, { method: 'DELETE' })
export const removeFile = (id: string) => api(`${BASE}files/${id}/delete/`, { method: 'DELETE' })

// For recipients

export const recipientPath = (id: string) => `${BASE}recipients/${encodeURIComponent(id)}/`
export const openTransfer = (id: string, password: string) =>
  api(`${recipientPath(id)}view/`, { method: 'POST', body: { password }, schema: openedTransferSchema })
export const getDownload = (id: string, fileId: string, password: string) =>
  api(`${recipientPath(id)}files/${fileId}/download/`, {
    method: 'POST',
    body: { password },
    schema: downloadLinkSchema,
  })
export const getAllDownloads = (id: string, password: string) =>
  api(`${recipientPath(id)}files/download/`, {
    method: 'POST',
    body: { password },
    schema: z.array(downloadLinkSchema),
  })
