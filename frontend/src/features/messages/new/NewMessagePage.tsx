import { zodResolver } from '@hookform/resolvers/zod'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { FormProvider, useForm } from 'react-hook-form'
import { Link } from 'react-router'
import { z } from 'zod'
import { FormError } from '@/components/common/FormError'
import { SendingFields } from '@/components/sending/SendingFields'
import { SentScreen } from '@/components/sending/SentScreen'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { showFormErrors } from '@/lib/forms/form-errors'
import { emptySending, HALF_DATE, hasHalfDate, sendingFields, toExpiry } from '@/lib/forms/recipient-form'
import { createMessage, messageKeys } from '@/features/messages/api'
import { MessagePreview } from './MessagePreview'

const schema = z.object({
  title: z.string().trim().min(1, 'Enter a title.'),
  content: z.string().refine((value) => value.trim() !== '', 'Write a message.'),
  ...sendingFields,
})

export function NewMessagePage() {
  const queryClient = useQueryClient()
  const form = useForm<z.infer<typeof schema>>({
    resolver: zodResolver(schema),
    defaultValues: { title: '', content: '', ...emptySending },
  })
  const { errors } = form.formState
  const create = useMutation({
    mutationFn: createMessage,
    // The text shouldn't stay in memory once it's sent.
    gcTime: 0,
    onSuccess: () => {
      // Nothing of the text is needed any more.
      form.reset()
      return queryClient.invalidateQueries({ queryKey: messageKeys.all })
    },
    onError: (error) => showFormErrors(form, error),
  })

  if (create.isSuccess) {
    return (
      <SentScreen
        title="Your message is on its way"
        listTo="/messages"
        listLabel="Go to your messages"
        againLabel="Write another"
        onAgain={() => create.reset()}
      />
    )
  }
  return (
    <FormProvider {...form}>
      <form
        noValidate
        className="space-y-8"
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
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">New message</h1>
        <div className="grid items-start gap-8 lg:grid-cols-[1.3fr_1fr]">
        <FieldGroup className="rise rounded-xl border bg-card p-5 sm:p-8">
          <Field data-invalid={!!errors.title}>
            <FieldLabel htmlFor="title">Title</FieldLabel>
            <Input id="title" autoComplete="off" aria-invalid={!!errors.title} {...form.register('title')} />
            <FieldError errors={[errors.title]} />
          </Field>
          <Field data-invalid={!!errors.content}>
            <FieldLabel htmlFor="content">Message</FieldLabel>
            <Textarea id="content" className="min-h-48" rows={8} aria-invalid={!!errors.content} {...form.register('content')} />
            <FieldDescription>You can't read or change it here after sending.</FieldDescription>
            <FieldError errors={[errors.content]} />
          </Field>
          <SendingFields />
          <FormError message={errors.root?.message} />
          <div className="flex gap-2">
            <Button type="submit" size="lg" disabled={create.isPending}>Send message</Button>
            {create.isPending ? (
              <Button size="lg" variant="ghost" disabled>Cancel</Button>
            ) : (
              <Button size="lg" variant="ghost" asChild><Link to="/messages">Cancel</Link></Button>
            )}
          </div>
        </FieldGroup>
        <MessagePreview />
        </div>
      </form>
    </FormProvider>
  )
}
