import { keepPreviousData, queryOptions } from '@tanstack/react-query'
import { api } from '@/lib/api'
import { messagePageSchema } from './schemas'

export const messageKeys = { all: ['messages'] as const }

export const messageListQuery = (page: number) =>
  queryOptions({
    queryKey: [...messageKeys.all, 'list', page],
    queryFn: ({ signal }) =>
      api(`/api/email-messages/list/?page_number=${page}`, { schema: messagePageSchema, signal }),
    placeholderData: keepPreviousData,
  })

export const toggleMessageRevoked = (id: string, keepalive: boolean) =>
  api(`/api/email-messages/messages/${id}/revoke/`, { method: 'PATCH', keepalive })
