import { useCallback, useState } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Controller, FormProvider, useForm } from 'react-hook-form'
import { Link } from 'react-router'
import { z } from 'zod'
import { FormError } from '@/components/common/FormError'
import { SendingFields } from '@/components/sending/SendingFields'
import { SentScreen } from '@/components/sending/SentScreen'
import { Button } from '@/components/ui/button'
import { FieldGroup } from '@/components/ui/field'
import { showFormErrors } from '@/lib/forms/form-errors'
import { emptySending, HALF_DATE, hasHalfDate, sendingFields, toExpiry } from '@/lib/forms/recipient-form'
import { createTransfer, transferKeys } from '@/features/transfers/api'
import { FilePicker } from '@/features/transfers/upload/FilePicker'
import { fileProblem, UploadSession } from '@/features/transfers/upload/upload'
import { UploadProgress } from '@/features/transfers/upload/UploadProgress'
import { useUpload } from '@/features/transfers/upload/use-upload'

const schema = z.object({
  files: z
    .array(z.instanceof(File))
    .min(1, 'Choose at least one file.')
    .superRefine((files, context) => {
      const problem = files.map(fileProblem).find(Boolean)
      if (problem) context.addIssue({ code: 'custom', message: problem })
    }),
  ...sendingFields,
})

export function NewTransferPage() {
  const queryClient = useQueryClient()
  const [isSent, setIsSent] = useState(false)
  const { session, begin, clear } = useUpload()
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { files: [], ...emptySending },
  })
  const { errors } = form.formState
  // Django names the file by its position. The form shows one message for all of them.
  const fileErrors = errors.files as { message?: string } | { file_name?: { message?: string }; file_size?: { message?: string } }[] | undefined
  const fileError = Array.isArray(fileErrors)
    ? fileErrors.flatMap((error) => [error?.file_name?.message, error?.file_size?.message]).find(Boolean)
    : fileErrors?.message

  const refresh = useCallback(() => queryClient.invalidateQueries({ queryKey: transferKeys.all }), [queryClient])
  const create = useMutation({
    mutationFn: createTransfer,
    onSuccess: ({ transfer, uploads }, { files }) => {
      begin(new UploadSession({ transferId: transfer.transfer_id, uploads, files, isNew: true }))
      return refresh()
    },
    onError: (error) => showFormErrors(form, error),
  })
  const onDone = useCallback(() => {
    setIsSent(true)
    void refresh()
  }, [refresh])

  if (isSent) {
    return (
      <SentScreen
        title="Files sent"
        listTo="/transfers"
        listLabel="Go to your transfers"
        againLabel="Send more files"
        onAgain={() => {
          clear()
          form.reset()
          setIsSent(false)
        }}
      />
    )
  }
  if (session) {
    return (
      <div className="rise mx-auto max-w-2xl space-y-6 rounded-xl border bg-card p-6 sm:p-10">
        <h1 className="text-3xl font-semibold tracking-tight">Sending your files</h1>
        <p className="text-muted-foreground">Keep this page open. Recipients are emailed once every file has arrived.</p>
        <UploadProgress
          session={session}
          onDone={onDone}
          onCancelled={() => {
            clear()
            void refresh()
          }}
        />
      </div>
    )
  }
  return (
    <FormProvider {...form}>
      <form
        noValidate
        className="mx-auto max-w-2xl space-y-8"
        onSubmit={(event) => {
          if (hasHalfDate(event.currentTarget)) {
            event.preventDefault()
            form.setError('expires_at', { message: HALF_DATE })
            return
          }
          void form.handleSubmit(({ expires_at, ...values }) =>
            create.mutate({ ...values, expires_at: toExpiry(expires_at) }),
          )(event)
        }}
      >
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">New transfer</h1>
        <FieldGroup className="rise rounded-xl border bg-card p-5 sm:p-8">
          <Controller
            control={form.control}
            name="files"
            render={({ field }) => (
              <FilePicker
                files={field.value}
                error={fileError}
                onChange={(files) => {
                  form.clearErrors('files')
                  field.onChange(files)
                }}
              />
            )}
          />
          <SendingFields />
          <FormError message={errors.root?.message} />
          <div className="flex gap-2">
            <Button type="submit" size="lg" disabled={create.isPending}>Send files</Button>
            {create.isPending ? (
              <Button size="lg" variant="ghost" disabled>Cancel</Button>
            ) : (
              <Button size="lg" variant="ghost" asChild><Link to="/transfers">Cancel</Link></Button>
            )}
          </div>
        </FieldGroup>
      </form>
    </FormProvider>
  )
}
