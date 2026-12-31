import { useEffect, useSyncExternalStore } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useBlocker } from 'react-router'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Progress } from '@/components/ui/progress'
import { errorMessage } from '@/lib/forms/form-errors'
import { formatSize } from '@/lib/format'
import type { UploadItem, UploadSession } from './upload'

const LABELS: Record<UploadItem['state'], string> = {
  waiting: 'Waiting', sending: 'Uploading', sent: 'Uploaded', failed: 'Failed',
}

/** Shows a running upload, and warns before the page is left while it isn't finished. */
export function UploadProgress({ session, onDone, onCancelled }: {
  session: UploadSession
  onDone: () => void
  onCancelled: () => void
}) {
  const { phase, items, error } = useSyncExternalStore(session.subscribe, session.getState)
  const isUnfinished = phase !== 'done' && phase !== 'cancelled'
  const blocker = useBlocker(isUnfinished)
  const cancel = useMutation({
    mutationFn: () => session.cancel(),
    onError: (e) => toast.error("Couldn't remove the unfinished upload", { description: errorMessage(e) }),
    onSettled: onCancelled,
  })

  useEffect(() => {
    if (phase === 'done') onDone()
  }, [phase, onDone])

  useEffect(() => {
    if (!isUnfinished) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [isUnfinished])

  const total = items.reduce((sum, item) => sum + item.file.size, 0)
  const sent = items.reduce((sum, item) => sum + Math.min(item.sent, item.file.size), 0)
  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between gap-4">
        <span aria-hidden="true" className="text-5xl font-semibold tracking-tight text-primary tabular-nums">
          {Math.floor((sent / total) * 100)}%
        </span>
        <p role="status" className="text-sm text-muted-foreground">
          {phase === 'confirming' ? 'Checking the files…' : `${formatSize(sent)} of ${formatSize(total)} uploaded`}
        </p>
      </div>
      <Progress value={(sent / total) * 100} aria-label="Upload progress" />
      <ul className="divide-y rounded-lg border bg-card text-sm">
        {items.map((item) => (
          <li key={item.fileId} className="flex justify-between gap-4 p-3">
            <span className="min-w-0 break-words">{item.file.name}</span>
            <span className={item.state === 'failed' ? 'text-destructive' : 'text-muted-foreground'}>{LABELS[item.state]}</span>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      <div className="flex flex-wrap gap-2">
        {phase === 'stuck' && <Button onClick={() => session.retryFiles()}>Send the failed files again</Button>}
        {phase === 'unconfirmed' && <Button onClick={() => void session.confirm()}>Try again</Button>}
        {/* While Django confirms, the recipients may already be getting their emails. */}
        {isUnfinished && (
          <Button variant="outline" disabled={phase === 'confirming' || cancel.isPending} onClick={() => cancel.mutate()}>
            Cancel upload
          </Button>
        )}
      </div>
      <AlertDialog open={blocker.state === 'blocked'}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Leave and stop the upload?</AlertDialogTitle>
            <AlertDialogDescription>
              The files haven't been sent yet. You'd have to choose them again to finish.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel onClick={() => blocker.reset?.()}>Stay</AlertDialogCancel>
            <AlertDialogAction variant="destructive" onClick={() => blocker.proceed?.()}>Leave</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
