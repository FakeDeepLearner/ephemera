import type { FieldPath, FieldValues, UseFormReturn } from 'react-hook-form'
import { ApiError } from '@/lib/server/api'

/** Shows what Django refused: next to the fields it names, or else as one message for the form. */
export function showFormErrors<T extends FieldValues>(form: UseFormReturn<T>, error: unknown) {
  const fields = error instanceof ApiError ? Object.entries(error.fields) : []
  const values = form.getValues()
  let shown = false
  for (const [name, message] of fields) {
    // An error on a field that this form doesn't have would never be seen.
    if (name.split('.')[0] in values) {
      form.setError(name as FieldPath<T>, { message })
      shown = true
    }
  }
  if (!shown) form.setError('root', { message: errorMessage(error) })
}

export function errorMessage(error: unknown): string {
  return error instanceof ApiError ? error.message : 'Something went wrong. Please try again.'
}
