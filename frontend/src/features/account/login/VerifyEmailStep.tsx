import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useForm } from 'react-hook-form'
import { toast } from 'sonner'
import { z } from 'zod'
import { FormError } from '@/components/common/FormError'
import { Button } from '@/components/ui/button'
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ApiError } from '@/lib/server/api'
import { errorMessage, showFormErrors } from '@/lib/forms/form-errors'
import { logOut, pendingFlow, resendCode, sessionQuery, storeSession, verifyEmail } from '@/features/account/api'

const schema = z.object({ key: z.string().trim().min(1, 'Enter the code from the email.') })

export function VerifyEmailStep({ onExpired }: { onExpired: () => void }) {
  const queryClient = useQueryClient()
  const form = useForm({ resolver: zodResolver(schema), defaultValues: { key: '' } })
  const { errors } = form.formState

  /** A 409 means that this step is gone, for example after too many wrong codes. */
  const isGone = (error: unknown) => {
    if (!(error instanceof ApiError && error.status === 409)) return false
    onExpired()
    void queryClient.invalidateQueries({ queryKey: sessionQuery.queryKey })
    return true
  }
  const verify = useMutation({
    mutationFn: verifyEmail,
    gcTime: 0,
    onSuccess: (session) => storeSession(queryClient, session),
    onError: (error) => {
      if (!isGone(error)) showFormErrors(form, error)
    },
  })
  const resend = useMutation({
    mutationFn: resendCode,
    onSuccess: () => toast.success('We sent a new code.'),
    onError: async (error) => {
      let description = errorMessage(error)
      if (error instanceof ApiError && error.status === 409) {
        // Either this step is gone, or it's still open but allauth sends no more codes for it.
        const session = await queryClient.fetchQuery(sessionQuery).catch(() => null)
        if (session && pendingFlow(session) !== 'verify_email') return onExpired()
        description = 'No more codes can be sent here. Start over and log in again to get a new one.'
      }
      toast.error("Couldn't send a new code", { description })
    },
  })
  const startOver = useMutation({
    mutationFn: logOut,
    onSuccess: (session) => storeSession(queryClient, session),
    onError: (error) => toast.error("Couldn't start over", { description: errorMessage(error) }),
  })
  const isBusy = verify.isPending || resend.isPending || startOver.isPending

  return (
    <div className="space-y-6">
      <p className="text-muted-foreground">We emailed you a code. Enter it here to confirm your address.</p>
      <form noValidate onSubmit={form.handleSubmit(({ key }) => verify.mutate(key))}>
        <FieldGroup>
          <Field data-invalid={!!errors.key}>
            <FieldLabel htmlFor="code">Code</FieldLabel>
            <Input
              id="code"
              autoComplete="one-time-code"
              autoCapitalize="characters"
              spellCheck={false}
              placeholder="XXXX-XXXX"
              aria-invalid={!!errors.key}
              {...form.register('key')}
            />
            <FieldError errors={[errors.key]} />
          </Field>
          <FormError message={errors.root?.message} />
          <Button type="submit" disabled={isBusy}>Confirm address</Button>
        </FieldGroup>
      </form>
      <div className="flex flex-wrap gap-2">
        <Button variant="outline" size="sm" disabled={isBusy} onClick={() => resend.mutate()}>Send another code</Button>
        <Button variant="ghost" size="sm" disabled={isBusy} onClick={() => startOver.mutate()}>
          Start over
        </Button>
      </div>
    </div>
  )
}
