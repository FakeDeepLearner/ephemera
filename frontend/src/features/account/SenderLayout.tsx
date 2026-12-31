import { useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleUserRoundIcon } from 'lucide-react'
import { Link, Navigate, NavLink, Outlet, useLocation } from 'react-router'
import { toast } from 'sonner'
import { LoadError } from '@/components/common/LoadError'
import { Logo } from '@/components/brand/Logo'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { ApiError } from '@/lib/server/api'
import { flushDelayedToggles } from '@/lib/access/delayed-toggle'
import { errorMessage } from '@/lib/forms/form-errors'
import { logOut, sessionQuery, storeSession } from './api'

const LINKS = [
  { to: '/messages', label: 'Messages' },
  { to: '/transfers', label: 'Transfers' },
]

/** Around every page for senders. Lets nobody in who isn't logged in. */
export function SenderLayout() {
  const { pathname, search } = useLocation()
  const { data: session, error, refetch } = useQuery(sessionQuery)
  useSessionCheckOnRefusal()

  if (!session) {
    return error ? <main className="mx-auto max-w-4xl p-8"><LoadError error={error} onRetry={refetch} /></main> : null
  }
  if (!session.meta.is_authenticated) {
    return <Navigate to={`/login?next=${encodeURIComponent(pathname + search)}`} replace />
  }
  return (
    <div className="backdrop min-h-svh">
      <header className="glass sticky top-0 z-40 border-b">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-2 px-4 sm:gap-4">
          <Link to="/messages" aria-label="Veilpost" className="flex"><Logo className="max-sm:text-[0px] max-sm:gap-0" /></Link>
          <nav aria-label="Main" className="flex flex-1 gap-1 text-sm">
            {LINKS.map(({ to, label }) => (
              <NavLink
                key={to}
                to={to}
                viewTransition
                className="rounded-full px-3 py-1.5 text-muted-foreground transition-colors hover:text-foreground aria-[current=page]:bg-primary/12 aria-[current=page]:font-medium aria-[current=page]:text-primary"
              >
                {label}
              </NavLink>
            ))}
          </nav>
          <ThemeSwitch />
          <AccountMenu email={session.data.user?.email ?? ''} />
        </div>
      </header>
      <main className="mx-auto max-w-6xl px-4 py-8 sm:py-12"><Outlet /></main>
    </div>
  )
}

function AccountMenu({ email }: { email: string }) {
  const queryClient = useQueryClient()
  const leave = useMutation({
    mutationFn: async () => {
      // A revoke that's still waiting can't be sent once the session is gone.
      await flushDelayedToggles()
      return logOut()
    },
    onSuccess: (session) => storeSession(queryClient, session),
    onError: (error) => toast.error("Couldn't log out", { description: errorMessage(error) }),
  })
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="ghost" size="icon" aria-label="Account"><CircleUserRoundIcon className="size-5" /></Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel className="max-w-64 truncate font-normal text-muted-foreground">{email}</DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem disabled={leave.isPending} onSelect={() => leave.mutate()}>Log out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Django answers 403 both to someone who isn't logged in and to a refused action. Loading the
    session again tells which one it was, and the layout then does the right thing. */
function useSessionCheckOnRefusal() {
  const queryClient = useQueryClient()
  useEffect(() => {
    const check = (event: { type: string; action?: { type: string; error?: unknown } }) => {
      const error = event.type === 'updated' && event.action?.type === 'error' && event.action.error
      if (error instanceof ApiError && error.status === 403) {
        void queryClient.invalidateQueries({ queryKey: sessionQuery.queryKey })
      }
    }
    const stops = [queryClient.getQueryCache().subscribe(check), queryClient.getMutationCache().subscribe(check)]
    return () => stops.forEach((stop) => stop())
  }, [queryClient])
}
