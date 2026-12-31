import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { FormError } from '@/components/common/FormError'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ApiError } from '@/lib/server/api'
import { showFormErrors } from '@/lib/forms/form-errors'
import { sessionQuery, storeSession } from '@/features/account/api'
import { credentialsSchema, type Credentials, type Session } from '@/features/account/schemas'

/** Email and password, for both logging in and signing up. */
export function AccountForm({ kind, submit }: {
  kind: 'login' | 'signup'
  submit: (credentials: Credentials) => Promise<Session>
}) {
  const isSignup = kind === 'signup'
  const queryClient = useQueryClient()
  const form = useForm<Credentials>({
    resolver: zodResolver(credentialsSchema),
    defaultValues: { email: '', password: '' },
  })
  const { errors } = form.formState
  const send = useMutation({
    mutationFn: submit,
    gcTime: 0,
    onSuccess: (session) => storeSession(queryClient, session),
    onError: (error) => {
      // Already logged in, for example in another tab. The new session moves the page on.
      if (error instanceof ApiError && error.status === 409) {
        return queryClient.invalidateQueries({ queryKey: sessionQuery.queryKey })
      }
      showFormErrors(form, error)
    },
  })

  return (
    <form noValidate onSubmit={form.handleSubmit((values) => send.mutate(values))}>
      <FieldGroup>
        <Field data-invalid={!!errors.email}>
          <FieldLabel htmlFor="email">Email</FieldLabel>
          <Input id="email" type="email" autoComplete="email" aria-invalid={!!errors.email} {...form.register('email')} />
          <FieldError errors={[errors.email]} />
        </Field>
        <Field data-invalid={!!errors.password}>
          <FieldLabel htmlFor="password">Password</FieldLabel>
          <Input
            id="password"
            type="password"
            autoComplete={isSignup ? 'new-password' : 'current-password'}
            aria-invalid={!!errors.password}
            {...form.register('password')}
          />
          {isSignup && <FieldDescription>At least 8 characters, and not only digits.</FieldDescription>}
          <FieldError errors={[errors.password]} />
        </Field>
        <FormError message={errors.root?.message} />
        <Button type="submit" size="lg" disabled={send.isPending}>
          {isSignup ? 'Create account' : 'Log in'}
        </Button>
      </FieldGroup>
    </form>
  )
}
