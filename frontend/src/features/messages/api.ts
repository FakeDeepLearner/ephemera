import { keepPreviousData, queryOptions } from '@tanstack/react-query'
import { api } from '@/lib/server/api'
import { listParams, type ListView } from '@/lib/list/list-view'
import { overviewSchema, usageSchema, type Timespan } from '@/lib/server/pages'
import { messageContentSchema, messageDetailSchema, messagePageSchema } from './schemas'

const BASE = '/api/email-messages/'

export const messageKeys = { all: ['messages'] as const }

// For the sender

export const messageListQuery = (view: ListView) =>
  queryOptions({
    queryKey: [...messageKeys.all, 'list', view],
    queryFn: ({ signal }) => api(`${BASE}list/?${listParams(view)}`, { schema: messagePageSchema, signal }),
    placeholderData: keepPreviousData,
  })

export const messageOverviewQuery = queryOptions({
  queryKey: [...messageKeys.all, 'overview'],
  queryFn: ({ signal }) => api(`${BASE}overview/`, { schema: overviewSchema, signal }),
})

export const messageDetailQuery = (id: string) =>
  queryOptions({
    queryKey: [...messageKeys.all, 'detail', id],
    queryFn: ({ signal }) => api(`${BASE}messages/${id}/`, { schema: messageDetailSchema, signal }),
  })

export const viewCountQuery = (recipientId: string, timespan: Timespan) =>
  queryOptions({
    queryKey: [...messageKeys.all, 'views', recipientId, timespan],
    queryFn: ({ signal }) =>
      api(`${BASE}recipients/${recipientId}/statistics/?${new URLSearchParams({ timespan })}`, {
        schema: usageSchema,
        signal,
      }),
  })

export interface NewMessage {
  title: string
  content: string
  expires_at?: string
  recipients: { destination_email: string }[]
}
export const createMessage = (body: NewMessage) => api(`${BASE}create/`, { method: 'POST', body })
// Also for a single one: this sets the state, while messages/<id>/revoke/ flips whatever is stored.
export const setMessagesRevoked = (ids: string[], revoked: boolean, keepalive: boolean) =>
  api(`${BASE}bulk/revoke/`, { method: 'PATCH', body: { ids, revoked }, keepalive })
export const toggleRecipientRevoked = (id: string, keepalive: boolean) =>
  api(`${BASE}recipients/${id}/revoke/`, { method: 'PATCH', keepalive })
export const deleteMessages = (ids: string[]) => api(`${BASE}bulk/delete/`, { method: 'POST', body: { ids } })
export const deleteRecipient = (id: string) => api(`${BASE}recipients/${id}/delete/`, { method: 'DELETE' })

// For recipients

export const recipientPath = (id: string) => `${BASE}recipients/${encodeURIComponent(id)}/`
export const openMessage = (id: string, password: string) =>
  api(`${recipientPath(id)}view/`, { method: 'POST', body: { password }, schema: messageContentSchema })
