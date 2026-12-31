import { useState, type ReactNode } from 'react'
import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { api, ApiError } from '@/lib/server/api'
import { errorMessage, showFormErrors } from '@/lib/forms/form-errors'
import { EnvelopeScene } from '@/components/brand/EnvelopeScene'
import { FormError } from '@/components/common/FormError'
import { LoadError } from '@/components/common/LoadError'
import { NarrowLayout } from '@/components/layout/NarrowLayout'

const statusSchema = z.object({ password_requested: z.boolean() })
const passwordSchema = z.object({ password: z.string().trim().min(1, 'Enter the password from the email.') })

export interface Opened<T> {
  content: T
  /** Only with `keepPassword`. Otherwise it's empty, because nothing needs it any more. */
  password: string
  /** Opens it again with the same password, for example after the sender changed something. */
  reload: () => Promise<void>
  /** Ends the visit when the link has stopped working. */
  end: (message: string) => void
}

/**
 * The steps every recipient goes through before they see anything: ask for the password, which
 * is emailed once, and enter it. Nothing beyond the link's status is sent without a click,
 * because email scanners open links too.
 */
export function RecipientGate<T>({ title, path, open, keepPassword = false, children }: {
  title: string
  /** The recipient's address in the API, ending in a slash. */
  path: string
  open: (password: string) => Promise<T>
  keepPassword?: boolean
  children: (opened: Opened<T>) => ReactNode
}) {
  const [opened, setOpened] = useState<{ content: T; password: string } | null>(null)
  const [ended, setEnded] = useState<string | null>(null)
  const [hasPassword, setHasPassword] = useState(false)
  const status = useQuery({
    queryKey: ['recipient-link', path],
    queryFn: ({ signal }) => api(path, { schema: statusSchema, signal }),
    gcTime: 0,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  })

  const refusal = ended ?? (isRefused(status.error) ? status.error.message : null)
  if (refusal) {
    return <NarrowLayout title="This link doesn't work"><p role="alert">{refusal}</p></NarrowLayout>
  }
  if (opened) {
    return children({
      ...opened,
      reload: async () => setOpened({ content: await open(opened.password), password: opened.password }),
      end: setEnded,
    })
  }
  if (!status.data) {
    return (
      <NarrowLayout title={title}>
        {status.error ? (
          <LoadError error={status.error} onRetry={status.refetch} />
        ) : (
          <Skeleton className="h-32" aria-label="Loading" />
        )}
      </NarrowLayout>
    )
  }
  return (
    <NarrowLayout title={title} visual={<EnvelopeScene />}>
      {hasPassword || status.data.password_requested ? (
        <PasswordStep
          open={open}
          onOpened={(content, password) => setOpened({ content, password: keepPassword ? password : '' })}
          onRefused={setEnded}
        />
      ) : (
        <RequestStep path={path} onSkip={() => setHasPassword(true)} onSent={() => setHasPassword(true)} refresh={status.refetch} />
      )}
    </NarrowLayout>
  )
}

/** The link is wrong, revoked or expired. Trying again won't help. */
function isRefused(error: unknown): error is ApiError {
  return error instanceof ApiError && (error.status === 403 || error.status === 404)
}

function RequestStep({ path, onSkip, onSent, refresh }: {
  path: string
  onSkip: () => void
  onSent: () => void
  refresh: () => Promise<unknown>
}) {
  const request = useMutation({
    mutationFn: () => api(`${path}request-password/`, { method: 'POST' }),
    onSuccess: onSent,
    // Either the password was already sent, or the link has just stopped working. The status
    // says which: it leads to the password field, or to the reason.
    onError: (error) => (isRefused(error) ? refresh() : undefined),
  })
  return (
    <div className="space-y-6">
      <p className="text-muted-foreground">
        You need a password to open this. We'll email it to the address that received the link.
      </p>
      <p className="rounded-lg bg-primary/8 p-4 text-sm">
        <strong className="font-medium">The password is sent only once.</strong> Keep that email. If you lose it, the
        sender has to send everything again.
      </p>
      {request.error && !isRefused(request.error) && <FormError message={errorMessage(request.error)} />}
      <div className="flex flex-wrap gap-2">
        <Button size="lg" disabled={request.isPending} onClick={() => request.mutate()}>Email me the password</Button>
        <Button size="lg" variant="ghost" disabled={request.isPending} onClick={onSkip}>I already have my password</Button>
      </div>
    </div>
  )
}

function PasswordStep<T>({ open, onOpened, onRefused }: {
  open: (password: string) => Promise<T>
  onOpened: (content: T, password: string) => void
  onRefused: (message: string) => void
}) {
  const form = useForm({ resolver: zodResolver(passwordSchema), defaultValues: { password: '' } })
  const { errors } = form.formState
  const submit = useMutation({
    mutationFn: open,
    // Neither the password nor the content may stay in memory after the page is left.
    gcTime: 0,
    onSuccess: (content, password) => onOpened(content, password),
    onError: (error) => {
      if (isRefused(error)) onRefused(error.message)
      else if (error instanceof ApiError && error.status === 400) form.setError('password', { message: error.message })
      else showFormErrors(form, error)
    },
  })
  return (
    <form noValidate onSubmit={form.handleSubmit(({ password }) => submit.mutate(password))}>
      <FieldGroup>
        <Field data-invalid={!!errors.password}>
          <FieldLabel htmlFor="password">Password</FieldLabel>
          <Input
            id="password"
            type="password"
            autoComplete="off"
            aria-invalid={!!errors.password}
            {...form.register('password')}
          />
          <FieldDescription>
            It's in a separate email, sent to the address that received the link. It can't be sent again, so if you
            lost it, ask the sender to send everything again.
          </FieldDescription>
          <FieldError errors={[errors.password]} />
        </Field>
        <FormError message={errors.root?.message} />
        <Button type="submit" size="lg" disabled={submit.isPending}>Open</Button>
      </FieldGroup>
    </form>
  )
}
