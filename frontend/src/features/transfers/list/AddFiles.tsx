import { useCallback, useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Field, FieldLabel } from '@/components/ui/field'
import { errorMessage } from '@/lib/forms/form-errors'
import { addFiles } from '@/features/transfers/api'
import { FilePicker } from '@/features/transfers/upload/FilePicker'
import type { Transfer } from '@/features/transfers/schemas'
import { fileProblem, UploadSession } from '@/features/transfers/upload/upload'
import { UploadProgress } from '@/features/transfers/upload/UploadProgress'
import { useUpload } from '@/features/transfers/upload/use-upload'

/** Adds files to a transfer, or finishes one whose upload was interrupted. */
export function AddFiles({ transfer, isRevoked, refresh, onBusyChange }: {
  transfer: Transfer
  isRevoked: boolean
  refresh: () => Promise<unknown>
  /** True while an upload runs, when the panel around this has to stay open. */
  onBusyChange: (isBusy: boolean) => void
}) {
  const [files, setFiles] = useState<File[]>([])
  const [notify, setNotify] = useState(false)
  const [error, setError] = useState<string>()
  const { session, begin, clear } = useUpload()
  const isSent = transfer.sent_at !== null
  const unfinished = transfer.files.filter((file) => file.uploaded_at === null)

  const finish = useCallback(() => {
    clear()
    onBusyChange(false)
    setFiles([])
    setNotify(false)
    void refresh()
    // `clear` only calls a state setter, so its identity doesn't matter.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onBusyChange, refresh])
  const onDone = useCallback(() => {
    toast.success(isSent ? 'Files added.' : 'Files sent. Each recipient gets an email with their own link.')
    finish()
  }, [finish, isSent])
  const add = useMutation({
    mutationFn: (chosen: File[]) => addFiles(transfer.transfer_id, chosen),
    // Already now, so that the panel can't be closed while Django answers.
    onMutate: () => onBusyChange(true),
    onSuccess: ({ uploads }, chosen) => {
      begin(new UploadSession({
        transferId: transfer.transfer_id,
        uploads,
        files: chosen,
        isNew: false,
        notifyRecipients: notify,
        // Django only confirms once every file has arrived, and these never will.
        replaces: unfinished.map((file) => file.file_id),
      }))
    },
    onError: (e) => {
      onBusyChange(false)
      setError(errorMessage(e))
    },
  })

  if (session) return <UploadProgress session={session} onDone={onDone} onCancelled={finish} />
  if (!isSent && isRevoked) {
    return <p className="text-sm text-muted-foreground">Restore this transfer to finish sending it.</p>
  }
  return (
    <form
      noValidate
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault()
        const problem = files.length === 0 ? 'Choose at least one file.' : files.map(fileProblem).find(Boolean)
        setError(problem ?? undefined)
        if (!problem) add.mutate(files)
      }}
    >
      <h3 className="font-medium">{isSent ? 'Add files' : 'Finish sending'}</h3>
      {unfinished.length > 0 && (
        <p className="text-sm text-muted-foreground">
          Some uploads were interrupted. Choose those files again. The unfinished ones are then replaced.
        </p>
      )}
      <FilePicker
        files={files}
        error={error}
        disabled={add.isPending}
        onChange={(next) => {
          setError(undefined)
          setFiles(next)
        }}
      />
      {isSent && !isRevoked && (
        <Field orientation="horizontal">
          <Checkbox id="notify" checked={notify} onCheckedChange={(value) => setNotify(value === true)} />
          <FieldLabel htmlFor="notify" className="font-normal">Email the recipients about the new files</FieldLabel>
        </Field>
      )}
      <Button type="submit" variant="outline" disabled={add.isPending}>{isSent ? 'Add files' : 'Send files'}</Button>
    </form>
  )
}
