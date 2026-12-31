import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { Link, useNavigate, useParams } from 'react-router'
import { z } from 'zod'
import { FormError } from '@/components/common/FormError'
import { LoadError } from '@/components/common/LoadError'
import { AccountLayout } from '@/components/layout/NarrowLayout'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Skeleton } from '@/components/ui/skeleton'
import { ApiError } from '@/lib/server/api'
import { showFormErrors } from '@/lib/forms/form-errors'
import { requestPasswordReset, resetKeyQuery, sessionQuery, setNewPassword, storeSession } from '@/features/account/api'
import { emailField } from '@/features/account/schemas'

const requestSchema = z.object({ email: emailField })
const passwordSchema = z.object({ password: z.string().min(1, 'Enter a new password.') })

export function RequestResetPage() {
  // Loaded first, because this request also sets the CSRF cookie that the form needs.
  const session = useQuery(sessionQuery)
  const form = useForm({ resolver: zodResolver(requestSchema), defaultValues: { email: '' } })
  const { errors } = form.formState
  const request = useMutation({
    mutationFn: requestPasswordReset,
    onError: (error) => showFormErrors(form, error),
  })

  return (
    <AccountLayout title="Reset your password">
      {request.isSuccess ? (
        // The same whether or not the account exists.
        <p role="status">If there's an account for that address, we've emailed a link. It works once, for 3 days.</p>
      ) : session.isPending ? (
        <Skeleton className="h-32" aria-label="Loading" />
      ) : !session.data ? (
        <LoadError error={session.error} onRetry={session.refetch} />
      ) : (
        <form noValidate onSubmit={form.handleSubmit(({ email }) => request.mutate(email))}>
          <FieldGroup>
            <Field data-invalid={!!errors.email}>
              <FieldLabel htmlFor="email">Email</FieldLabel>
              <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...form.register('email')} />
              <FieldDescription>We'll email you a link to choose a new password.</FieldDescription>
              <FieldError errors={[errors.email]} />
            </Field>
            <FormError message={errors.root?.message} />
            <Button type="submit" disabled={request.isPending}>Send the link</Button>
          </FieldGroup>
        </form>
      )}
      <p className="text-sm">
        <Link className="text-primary underline underline-offset-4" to="/login">Back to log in</Link>
      </p>
    </AccountLayout>
  )
}

export function NewPasswordPage() {
  const { key = '' } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const session = useQuery(sessionQuery)
  const check = useQuery(resetKeyQuery(key))
  const form = useForm({ resolver: zodResolver(passwordSchema), defaultValues: { password: '' } })
  const { errors } = form.formState
  const save = useMutation({
    mutationFn: (password: string) => setNewPassword({ key, password }),
    gcTime: 0,
    onSuccess: (answer) => {
      form.reset()
      storeSession(queryClient, answer)
      return navigate('/login', { replace: true, state: { notice: 'Your password was changed. Log in with the new one.' } })
    },
    onError: (error) => {
      if (!isDeadLink(error)) showFormErrors(form, error)
    },
  })
  const loadError = check.error ?? session.error

  return (
    <AccountLayout title="Choose a new password">
      {isDeadLink(check.error) || isDeadLink(save.error) ? (
        <div role="alert" className="space-y-4">
          <p>This link doesn't work any more. It was already used, has expired, or is incomplete.</p>
          <Button asChild><Link to="/reset-password">Get a new link</Link></Button>
        </div>
      ) : loadError ? (
        <LoadError error={loadError} onRetry={() => Promise.all([check.refetch(), session.refetch()])} />
      ) : check.isPending || session.isPending ? (
        <Skeleton className="h-32" aria-label="Checking the link" />
      ) : (
        <form noValidate onSubmit={form.handleSubmit(({ password }) => save.mutate(password))}>
          <FieldGroup>
            <Field data-invalid={!!errors.password}>
              <FieldLabel htmlFor="password">New password</FieldLabel>
              <Input
                id="password"
                type="password"
                autoComplete="new-password"
                aria-invalid={!!errors.password}
                {...form.register('password')}
              />
              <FieldDescription>At least 8 characters, and not only digits.</FieldDescription>
              <FieldError errors={[errors.password]} />
            </Field>
            <FormError message={errors.root?.message} />
            <Button type="submit" disabled={save.isPending}>Change password</Button>
          </FieldGroup>
        </form>
      )}
    </AccountLayout>
  )
}

/** Used up, too old or wrong. A weak password is a 400 as well, but on its own field. */
function isDeadLink(error: unknown): boolean {
  return error instanceof ApiError && error.status === 400 && 'key' in error.fields
}
