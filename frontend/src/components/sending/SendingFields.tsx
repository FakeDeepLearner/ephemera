import { PlusIcon, XIcon } from 'lucide-react'
import { useFieldArray, useFormContext } from 'react-hook-form'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { inputDateIn, type SendingValues } from '@/lib/forms/recipient-form'

const PRESETS = [
  { label: '1 hour', hours: 1 },
  { label: '1 day', hours: 24 },
  { label: '7 days', hours: 24 * 7 },
  { label: '30 days', hours: 24 * 30 },
]

/** Recipients and expiry date. Goes inside a FormProvider. */
export function SendingFields() {
  const { control, register, setValue, formState: { errors } } = useFormContext<SendingValues>()
  const { fields, append, remove } = useFieldArray({ control, name: 'recipients' })
  const listError = errors.recipients?.message ?? errors.recipients?.root?.message
  return (
    <>
      <FieldSet>
        <FieldLegend variant="label">Recipients</FieldLegend>
        <FieldGroup className="gap-3">
          {fields.map((field, index) => {
            const error = errors.recipients?.[index]?.destination_email
            return (
              <Field key={field.id} data-invalid={!!error}>
                <div className="flex gap-2">
                  <Input
                    type="email"
                    autoComplete="off"
                    placeholder="name@example.com"
                    aria-label={`Recipient ${index + 1}`}
                    aria-invalid={!!error}
                    {...register(`recipients.${index}.destination_email`)}
                  />
                  {fields.length > 1 && (
                    <Button type="button" variant="ghost" size="icon" aria-label={`Remove recipient ${index + 1}`} onClick={() => remove(index)}>
                      <XIcon />
                    </Button>
                  )}
                </div>
                <FieldError errors={[error]} />
              </Field>
            )
          })}
        </FieldGroup>
        {listError && <FieldError>{listError}</FieldError>}
        <Button type="button" variant="outline" size="sm" className="self-start" onClick={() => append({ destination_email: '' })}>
          <PlusIcon /> Add recipient
        </Button>
      </FieldSet>
      <Field data-invalid={!!errors.expires_at}>
        <FieldLabel htmlFor="expires_at">Expires</FieldLabel>
        <div className="flex flex-wrap gap-2">
          {PRESETS.map(({ label, hours }) => (
            <Button
              key={label}
              type="button"
              variant="outline"
              size="sm"
              className="rounded-full"
              aria-label={`Expires in ${label}`}
              onClick={() => setValue('expires_at', inputDateIn(hours), { shouldDirty: true, shouldValidate: true })}
            >
              {label}
            </Button>
          ))}
        </div>
        <Input id="expires_at" type="datetime-local" className="sm:max-w-64" aria-invalid={!!errors.expires_at} {...register('expires_at')} />
        <FieldDescription>Nobody can open it after that. Leave it empty for 24 hours from now.</FieldDescription>
        <FieldError errors={[errors.expires_at]} />
      </Field>
    </>
  )
}
