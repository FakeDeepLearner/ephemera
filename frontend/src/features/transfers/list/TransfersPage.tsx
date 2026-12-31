import { useCallback, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileIcon, FilesIcon } from 'lucide-react'
import { toast } from 'sonner'
import { ConfirmDelete } from '@/components/common/ConfirmDelete'
import { ListPage } from '@/components/list-page/ListPage'
import { SentItems } from '@/components/sent-items/SentItems'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/server/api'
import { errorMessage } from '@/lib/forms/form-errors'
import { formatSize, isPast } from '@/lib/format'
import { TRANSFER_FILTERS, useListView } from '@/lib/list/list-view'
import { useAccess, type Sent } from '@/lib/access/use-access'
import { AddFiles } from './AddFiles'
import {
  deleteRecipient, deleteTransfers, downloadCountQuery, removeFile, setTransfersRevoked, toggleRecipientRevoked,
  transferDetailQuery, transferKeys, transferListQuery, transferOverviewQuery,
} from '@/features/transfers/api'
import type { StoredFile, Transfer } from '@/features/transfers/schemas'

/** Transfers have no title, so their files name them. */
function nameOf({ files }: Transfer): string {
  if (files.length === 0) return 'No files'
  return files.length === 1 ? files[0].file_name : `${files[0].file_name} and ${files.length - 1} more`
}

const toSent = (transfer: Transfer): Sent => ({
  id: transfer.transfer_id,
  name: nameOf(transfer),
  createdAt: transfer.created_at,
  expiresAt: transfer.expires_at,
  isSent: transfer.sent_at !== null,
  revoked: transfer.revoked,
  recipients: transfer.recipients,
})

export function TransfersPage() {
  const list = useListView(TRANSFER_FILTERS)
  const [openId, setOpenId] = useState<string | null>(null)
  const [isUploading, setIsUploading] = useState(false)
  const queryClient = useQueryClient()
  const query = useQuery(transferListQuery(list.view))
  const overview = useQuery(transferOverviewQuery)
  const detail = useQuery({ ...transferDetailQuery(openId ?? ''), enabled: openId !== null })

  const transfers = query.data?.results ?? []
  // A change can take the open transfer out of a filtered list. It stays open anyway, because
  // closing it would also stop an upload.
  const isGone = detail.error instanceof ApiError && detail.error.status === 404
  const kept = isGone ? undefined : detail.data?.transfer
  const openTransfer = transfers.find((transfer) => transfer.transfer_id === openId) ?? kept
  const items = transfers.map(toSent)
  const open = openTransfer && toSent(openTransfer)
  const refresh = useCallback(() => {
    // Other filters and pages would show their old answer first, with a revoked transfer as active.
    queryClient.removeQueries({ queryKey: transferKeys.all, type: 'inactive' })
    return queryClient.invalidateQueries({ queryKey: transferKeys.all })
  }, [queryClient])
  const access = useAccess({
    scope: 'transfer',
    items: openTransfer && !transfers.includes(openTransfer) ? [...items, toSent(openTransfer)] : items,
    sendItems: setTransfersRevoked,
    sendRecipient: toggleRecipientRevoked,
    refresh,
  })
  const remove = useMutation({
    mutationFn: async (ids: string[]) => {
      await access.sendWaiting()
      return deleteTransfers(ids)
    },
    onSuccess: (_, ids) => {
      toast.success(ids.length === 1 ? 'Transfer deleted' : `${ids.length} transfers deleted`)
      if (openId && ids.includes(openId)) setOpenId(null)
      // The last page is gone together with its transfers.
      if (list.page > 1 && items.every((item) => ids.includes(item.id))) list.setPage(list.page - 1)
      return refresh()
    },
    onError: (error, ids) => {
      toast.error(`Couldn't delete the ${ids.length === 1 ? 'transfer' : 'transfers'}`, { description: errorMessage(error) })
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

  /** What only transfers have in their panel. */
  function renderFiles(item: Sent) {
    if (!openTransfer) return null
    return (
      <>
        {!isUploading && <FileList files={openTransfer.files} refresh={refresh} />}
        {!isPast(openTransfer.expires_at) && (
          <AddFiles
            key={item.id}
            transfer={openTransfer}
            isRevoked={openTransfer.revoked || access.isRevoked(item)}
            refresh={refresh}
            onBusyChange={setIsUploading}
          />
        )}
      </>
    )
  }

  return (
    <ListPage
      title="Transfers"
      intro="The files you've sent, and who can still download them."
      noun="transfer"
      newTo="/transfers/new"
      empty="You haven't sent any files yet."
      emptyHint="Send files of up to 5 GB each. They stay behind a password until you withdraw them."
      query={query}
      overview={overview.data}
      list={list}
    >
      <SentItems
        items={items}
        open={open}
        onOpen={setOpenId}
        viewKey={JSON.stringify(list.view)}
        noun="transfer"
        icon={<FilesIcon />}
        access={access}
        countQuery={downloadCountQuery}
        countNoun="download"
        isDeleting={remove.isPending}
        isDeletingRecipient={removeRecipient.isPending}
        // Closing the panel would stop an upload.
        isLocked={isUploading}
        onDelete={remove.mutate}
        onDeleteRecipient={removeRecipient.mutate}
        renderExtra={renderFiles}
      />
    </ListPage>
  )
}

function FileList({ files, refresh }: { files: StoredFile[]; refresh: () => Promise<unknown> }) {
  const remove = useMutation({
    mutationFn: removeFile,
    onSuccess: refresh,
    onError: (error) => toast.error("Couldn't remove the file", { description: errorMessage(error) }),
  })
  const arrived = files.filter((file) => file.uploaded_at !== null).length
  return (
    <section className="space-y-3">
      <h3 className="font-medium">Files</h3>
      <ul className="divide-y rounded-lg border bg-card text-sm">
        {files.map(({ file_id, file_name, file_size, uploaded_at }) => {
          // A transfer needs at least one file, and unfinished ones don't count for that.
          const canRemove = uploaded_at === null ? files.length > 1 : arrived > 1
          return (
            <li key={file_id} className="flex items-center gap-3 p-3">
              <FileIcon className="size-4 shrink-0 text-primary" />
              <div className="min-w-0 flex-1">
                <p className="break-words">{file_name}</p>
                <p className="text-muted-foreground">
                  {formatSize(file_size)}{uploaded_at === null && ' · Upload not finished'}
                </p>
              </div>
              {canRemove && (
                <ConfirmDelete
                  trigger={
                    <Button variant="ghost" size="sm" className="text-destructive" disabled={remove.isPending} aria-label={`Remove ${file_name}`}>
                      Remove
                    </Button>
                  }
                  title={`Remove ${file_name}?`}
                  action="Remove"
                  onConfirm={() => remove.mutate(file_id)}
                >
                  Recipients can't download it any more. This can't be undone.
                </ConfirmDelete>
              )}
            </li>
          )
        })}
      </ul>
    </section>
  )
}
