import { useMutation } from '@tanstack/react-query'
import { DownloadIcon, FileIcon } from 'lucide-react'
import { useParams } from 'react-router'
import { FormError } from '@/components/common/FormError'
import { NarrowLayout } from '@/components/layout/NarrowLayout'
import { RecipientGate, type Opened } from '@/components/recipient/RecipientGate'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/server/api'
import { errorMessage } from '@/lib/forms/form-errors'
import { formatDateTime, formatSize } from '@/lib/format'
import { getAllDownloads, getDownload, openTransfer, recipientPath } from '@/features/transfers/api'
import { startDownload, startDownloads } from './download'
import type { OpenedTransfer } from '@/features/transfers/schemas'

export function OpenTransferPage() {
  const { recipientId = '' } = useParams()
  return (
    <RecipientGate
      key={recipientId}
      title="You have received files"
      path={recipientPath(recipientId)}
      open={(password) => openTransfer(recipientId, password)}
      // Every download asks for it again.
      keepPassword
    >
      {(opened) => <Files recipientId={recipientId} {...opened} />}
    </RecipientGate>
  )
}

function Files({ recipientId, content, password, reload, end }: Opened<OpenedTransfer> & { recipientId: string }) {
  const { files, expires_at } = content
  const download = useMutation({
    mutationFn: async (fileId: string | null) => {
      if (fileId) startDownload((await getDownload(recipientId, fileId, password)).download_url)
      else startDownloads((await getAllDownloads(recipientId, password)).map((link) => link.download_url))
    },
    gcTime: 0,
    onError: async (error) => {
      if (!(error instanceof ApiError)) return
      if (error.status === 403) end(error.message)
      // The sender removed that file. If the new list can't be loaded, the old one stays.
      if (error.status === 404) await reload().catch(() => undefined)
    },
  })

  return (
    <NarrowLayout title="Your files" isRevealed>
      <p className="text-muted-foreground">Available until {formatDateTime(expires_at)}.</p>
      {files.length === 0 && <p>There are no files here at the moment.</p>}
      <ul className="divide-y rounded-lg border">
        {files.map(({ file_id, file_name, file_size }) => (
          <li key={file_id} className="flex items-center gap-4 p-4">
            <FileIcon className="size-5 shrink-0 text-primary" />
            <div className="min-w-0 flex-1">
              <p className="font-medium break-words">{file_name}</p>
              <p className="text-sm text-muted-foreground">{formatSize(file_size)}</p>
            </div>
            <Button
              variant="outline"
              size="sm"
              disabled={download.isPending}
              aria-label={`Download ${file_name}`}
              onClick={() => download.mutate(file_id)}
            >
              <DownloadIcon /> Download
            </Button>
          </li>
        ))}
      </ul>
      {files.length > 1 && (
        <div className="space-y-2">
          <Button size="lg" disabled={download.isPending} onClick={() => download.mutate(null)}>Download all {files.length} files</Button>
          <p className="text-sm text-muted-foreground">Your browser may ask whether to allow several downloads.</p>
        </div>
      )}
      {download.isSuccess && <p role="status">Download started.</p>}
      {download.error && <FormError message={errorMessage(download.error)} />}
    </NarrowLayout>
  )
}
