import { queryOptions, type QueryClient } from '@tanstack/react-query'
import { api } from '@/lib/server/api'
import { sessionSchema, type Credentials, type Session } from './schemas'

const AUTH = '/_allauth/browser/v1/'
const ACCOUNT = 'account'
// 401 is allauth's normal answer for "not logged in yet".
const answer = { schema: sessionSchema, accept: [401] }

export const sessionQuery = queryOptions({
  queryKey: [ACCOUNT, 'session'],
  queryFn: ({ signal }) => api(`${AUTH}auth/session`, { ...answer, signal }),
})

/** Every account request answers with the new session. */
export function storeSession(queryClient: QueryClient, session: Session) {
  // One person's data must never show for the next one.
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== ACCOUNT })
  queryClient.setQueryData(sessionQuery.queryKey, session)
}

/** The step allauth is waiting for, such as "verify_email". */
export function pendingFlow(session: Session): string | undefined {
  return session.data.flows?.find((flow) => flow.is_pending)?.id
}

export const signUp = (body: Credentials) => api(`${AUTH}auth/signup`, { method: 'POST', body, ...answer })
export const logIn = (body: Credentials) => api(`${AUTH}auth/login`, { method: 'POST', body, ...answer })
export const logOut = () => api(`${AUTH}auth/session`, { method: 'DELETE', ...answer })
export const verifyEmail = (key: string) =>
  api(`${AUTH}auth/email/verify`, { method: 'POST', body: { key }, ...answer })
export const resendCode = () => api(`${AUTH}auth/email/verify/resend`, { method: 'POST' })

export const requestPasswordReset = (email: string) =>
  api(`${AUTH}auth/password/request`, { method: 'POST', body: { email } })
export const resetKeyQuery = (key: string) =>
  queryOptions({
    queryKey: [ACCOUNT, 'reset-key', key],
    queryFn: async ({ signal }) => {
      await api(`${AUTH}auth/password/reset`, { headers: { 'X-Password-Reset-Key': key }, signal })
      return true
    },
    gcTime: 0,
    staleTime: Infinity,
  })
export const setNewPassword = (body: { key: string; password: string }) =>
  api(`${AUTH}auth/password/reset`, { method: 'POST', body, ...answer })
