import { Link } from 'react-router'
import { Logo } from '@/components/brand/Logo'
import { Button } from '@/components/ui/button'

export function NotFoundPage() {
  return (
    <main className="backdrop flex min-h-svh flex-col items-center justify-center gap-4 px-4 text-center">
      <Logo />
      <h1 className="text-4xl font-semibold tracking-tight">This page doesn't exist</h1>
      <p className="text-muted-foreground">
        The address may be incomplete. If it came from an email, check that you copied all of it.
      </p>
      <Button variant="outline" asChild>
        <Link to="/">Go to the start page</Link>
      </Button>
    </main>
  )
}
