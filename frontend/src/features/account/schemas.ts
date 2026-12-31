import { z } from 'zod'

// allauth's answer to every account request, whether someone is logged in (200) or not (401).
export const sessionSchema = z.object({
  data: z.object({
    user: z.object({ email: z.string() }).optional(),
    flows: z.array(z.object({ id: z.string(), is_pending: z.boolean().optional() })).optional(),
  }),
  meta: z.object({ is_authenticated: z.boolean().nullable() }),
})
export type Session = z.infer<typeof sessionSchema>

export const emailField = z.email('Enter a valid email address.')

export const credentialsSchema = z.object({
  email: emailField,
  password: z.string().min(1, 'Enter a password.'),
})
export type Credentials = z.infer<typeof credentialsSchema>
