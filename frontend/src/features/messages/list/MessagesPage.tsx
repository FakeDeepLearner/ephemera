import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { MailIcon } from 'lucide-react'
import { toast } from 'sonner'
import { ListPage } from '@/components/list-page/ListPage'
import { SentItems } from '@/components/sent-items/SentItems'
import { ApiError } from '@/lib/server/api'
import { errorMessage } from '@/lib/forms/form-errors'
import { MESSAGE_FILTERS, useListView } from '@/lib/list/list-view'
import { useAccess, type Sent } from '@/lib/access/use-access'
import {
  deleteMessages, deleteRecipient, messageDetailQuery, messageKeys, messageListQuery, messageOverviewQuery,
  setMessagesRevoked, toggleRecipientRevoked, viewCountQuery,
} from '@/features/messages/api'
import type { Message } from '@/features/messages/schemas'

const toSent = (message: Message): Sent => ({
  id: message.message_id,
  name: message.title,
  createdAt: message.created_at,
  expiresAt: message.expires_at,
  isSent: true,
  revoked: message.revoked,
  recipients: message.recipients,
})

export function MessagesPage() {
  const list = useListView(MESSAGE_FILTERS)
  const [openId, setOpenId] = useState<string | null>(null)
  const queryClient = useQueryClient()
  const query = useQuery(messageListQuery(list.view))
  const overview = useQuery(messageOverviewQuery)
  const detail = useQuery({ ...messageDetailQuery(openId ?? ''), enabled: openId !== null })

  const items = (query.data?.results ?? []).map(toSent)
  // Revoking the open message can take it out of a filtered list, but not away from the reader.
  const isGone = detail.error instanceof ApiError && detail.error.status === 404
  const kept = detail.data && !isGone ? toSent(detail.data.message) : undefined
  const open = items.find((item) => item.id === openId) ?? kept
  const refresh = () => {
    // Other filters and pages would show their old answer first, with a revoked message as active.
    queryClient.removeQueries({ queryKey: messageKeys.all, type: 'inactive' })
    return queryClient.invalidateQueries({ queryKey: messageKeys.all })
  }
  const access = useAccess({
    scope: 'message',
    items: open && !items.includes(open) ? [...items, open] : items,
    sendItems: setMessagesRevoked,
    sendRecipient: toggleRecipientRevoked,
    refresh,
  })
  const remove = useMutation({
    mutationFn: async (ids: string[]) => {
      await access.sendWaiting()
      return deleteMessages(ids)
    },
    onSuccess: (_, ids) => {
      toast.success(ids.length === 1 ? 'Message deleted' : `${ids.length} messages deleted`)
      if (openId && ids.includes(openId)) setOpenId(null)
      // The last page is gone together with its messages.
      if (list.page > 1 && items.every((item) => ids.includes(item.id))) list.setPage(list.page - 1)
      return refresh()
    },
    onError: (error, ids) => {
      toast.error(`Couldn't delete the ${ids.length === 1 ? 'message' : 'messages'}`, { description: errorMessage(error) })
      // One of them may have been deleted in another tab.
      return refresh()
    },
  })
  const removeRecipient = useMutation({
    mutationFn: async (id: string) => {
      await access.sendWaiting()
      return deleteRecipient(id)
    },
    onSuccess: () => {
      toast.success('Recipient deleted')
      return refresh()
    },
    onError: (error) => toast.error("Couldn't delete the recipient", { description: errorMessage(error) }),
  })

  return (
    <ListPage
      title="Messages"
      intro="Everything you've sent, and who can still open it."
      noun="message"
      newTo="/messages/new"
      empty="You haven't sent any messages yet."
      emptyHint="Write something private. It stays behind a password, and it's gone when you decide."
      query={query}
      overview={overview.data}
      list={list}
    >
      <SentItems
        items={items}
        open={open}
        onOpen={setOpenId}
        viewKey={JSON.stringify(list.view)}
        noun="message"
        icon={<MailIcon />}
        access={access}
        countQuery={viewCountQuery}
        countNoun="view"
        isDeleting={remove.isPending}
        isDeletingRecipient={removeRecipient.isPending}
        onDelete={remove.mutate}
        onDeleteRecipient={removeRecipient.mutate}
      />
    </ListPage>
  )
}
