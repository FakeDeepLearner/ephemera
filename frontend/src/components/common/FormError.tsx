import { FieldError } from '@/components/ui/field'

/** An error that belongs to the whole form. */
export function FormError({ message }: { message?: string }) {
  return message ? <FieldError>{message}</FieldError> : null
}
