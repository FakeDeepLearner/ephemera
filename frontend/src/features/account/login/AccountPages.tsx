import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, Navigate, useLocation, useSearchParams } from 'react-router'
import { LoadError } from '@/components/common/LoadError'
import { AccountLayout } from '@/components/layout/NarrowLayout'
import { Skeleton } from '@/components/ui/skeleton'
import { AccountForm } from './AccountForm'
import { logIn, pendingFlow, sessionQuery, signUp } from '@/features/account/api'
import { returnAddress } from './return-address'
import { VerifyEmailStep } from './VerifyEmailStep'

const CODE_GONE = "That code can't be used any more. Log in again to get a new one."

export function LoginPage() {
  return <AccountPage kind="login" />
}

export function SignupPage() {
  return <AccountPage kind="signup" />
}

function AccountPage({ kind }: { kind: 'login' | 'signup' }) {
  const [params] = useSearchParams()
  const { search, state } = useLocation() as { search: string; state: { notice?: string } | null }
  const [codeGone, setCodeGone] = useState(false)
  // Loaded before any form: this request also sets the CSRF cookie that the forms need.
  const { data: session, error, refetch } = useQuery(sessionQuery)
  const title = kind === 'login' ? 'Log in' : 'Create an account'

  if (!session) {
    return (
      <AccountLayout title={title}>
        {error ? <LoadError error={error} onRetry={refetch} /> : <Skeleton className="h-56" aria-label="Loading" />}
      </AccountLayout>
    )
  }
  if (session.meta.is_authenticated) return <Navigate to={returnAddress(params.get('next'))} replace />

  const pending = pendingFlow(session)
  if (pending === 'verify_email') {
    return (
      <AccountLayout title="Confirm your address">
        <VerifyEmailStep onExpired={() => setCodeGone(true)} />
      </AccountLayout>
    )
  }
  if (codeGone && kind === 'signup') return <Navigate to={`/login${search}`} state={{ notice: CODE_GONE }} replace />

  const notice = codeGone ? CODE_GONE : state?.notice
  return (
    <AccountLayout title={title}>
      {notice && <p role="status">{notice}</p>}
      {pending && <p role="alert">This account needs a kind of login that Veilpost doesn't support.</p>}
      <AccountForm kind={kind} submit={kind === 'login' ? logIn : signUp} />
      <p className="text-sm text-muted-foreground">
        {kind === 'login' ? (
          <>
            <Link className="text-primary underline underline-offset-4" to="/reset-password">Forgot your password?</Link>
            {' '}No account yet?{' '}
            <Link className="text-primary underline underline-offset-4" to={`/signup${search}`}>Create one</Link>.
          </>
        ) : (
          <>
            Already have an account?{' '}
            <Link className="text-primary underline underline-offset-4" to={`/login${search}`}>Log in</Link>.
          </>
        )}
      </p>
    </AccountLayout>
  )
}
