import type { ReactNode } from 'react'
import { useQuery } from '@tanstack/react-query'
import { motion, useReducedMotion } from 'motion/react'
import { Link, Navigate } from 'react-router'
import { Avatar } from '@/components/common/Avatar'
import { Logo } from '@/components/brand/Logo'
import { Shafts } from '@/components/brand/Shafts'
import { ThemeSwitch } from '@/components/layout/ThemeSwitch'
import { Button } from '@/components/ui/button'
import { sessionQuery } from '@/features/account/api'
import { StillStory, Story } from './Story'

export function IntroPage() {
  // The page doesn't wait for the answer, so it also shows when the API can't be reached.
  const { data: session } = useQuery(sessionQuery)
  const isStill = useReducedMotion()
  if (session?.meta.is_authenticated) return <Navigate to="/messages" replace />

  return (
    // Not overflow-hidden anywhere around the story: that would stop it from sticking.
    <div className="backdrop min-h-svh">
      <header className="glass fixed inset-x-0 top-0 z-40">
        <div className="mx-auto flex h-16 max-w-6xl items-center gap-1 px-4 sm:px-8">
          <span className="mr-auto flex"><Logo /></span>
          <ThemeSwitch />
          <Button variant="ghost" asChild><Link to="/login" viewTransition>Log in</Link></Button>
        </div>
      </header>
      <main>
        {isStill ? <StillStory hero={<Hero />} /> : <Story hero={<Hero />} />}
        <Details />
        <section className="mx-auto max-w-6xl px-4 pb-16 sm:px-8 sm:pb-24">
          <div className="surface relative overflow-hidden rounded-3xl px-6 py-20 sm:px-14 sm:py-28">
            <Shafts share={1} />
            <div className="relative max-w-2xl space-y-8">
              <h2 className="text-4xl leading-[1.05] font-semibold tracking-tighter text-balance sm:text-6xl">
                Send something you can take back
              </h2>
              <Button size="lg" className="h-13 px-8 text-base" asChild>
                <Link to="/signup" viewTransition>Create an account</Link>
              </Button>
            </div>
          </div>
        </section>
      </main>
    </div>
  )
}

function Hero() {
  return (
    <div className="mx-auto flex max-w-5xl flex-col items-center gap-6 px-4 text-center">
      <h1 className="rise text-5xl leading-[0.98] font-semibold tracking-tighter text-balance sm:text-7xl lg:text-8xl">
        Securely send anything, to anyone.
      </h1>
      <p className="rise max-w-xl text-lg text-balance text-muted-foreground" style={{ animationDelay: '90ms' }}>
        You decide who can open it, and for how long.
      </p>
      <Button size="lg" className="rise h-13 px-8 text-base" style={{ animationDelay: '180ms' }} asChild>
        <Link to="/signup" viewTransition>Create an account</Link>
      </Button>
    </div>
  )
}

const PEOPLE = [
  { email: 'maria.lind@example.com', isOff: false },
  { email: 'tom.ek@example.com', isOff: true },
  { email: 'jo.hall@example.com', isOff: false },
]

function Details() {
  return (
    <section className="mx-auto grid max-w-6xl gap-5 px-4 py-24 sm:px-8 sm:py-36 lg:grid-cols-5">
      <Tile className="lg:col-span-3" title="Take it back from one person" text="Or from everyone at once. The others keep their access, and you can restore it later.">
        <ul className="w-full max-w-sm space-y-2">
          {PEOPLE.map(({ email, isOff }) => (
            <li key={email} className="flex items-center gap-3 rounded-xl border bg-background/60 p-3 text-sm">
              <Avatar email={email} isOff={isOff} />
              <span className="min-w-0 flex-1 truncate">{email}</span>
              <span className={isOff ? 'text-muted-foreground' : 'font-medium text-primary'}>{isOff ? 'Revoked' : 'Has access'}</span>
            </li>
          ))}
        </ul>
      </Tile>
      <Tile className="lg:col-span-2" title="It ends when you say" text="After an hour, a month, or any date you pick. After that, nobody can open it.">
        <div className="w-full max-w-xs">
          <p className="text-6xl font-semibold tracking-tighter tabular-nums sm:text-7xl">9 hours</p>
          <p className="mt-1 text-muted-foreground">left to open it</p>
          <div className="mt-5 h-1.5 rounded-full bg-foreground/10">
            <motion.div
              className="h-full origin-left rounded-full bg-primary shadow-[0_0_20px_var(--halo)]"
              initial={{ width: '100%' }}
              whileInView={{ width: '38%' }}
              viewport={{ once: true, amount: 1 }}
              transition={{ duration: 1.8, ease: [0.7, 0, 0.2, 1] }}
            />
          </div>
        </div>
      </Tile>
      <Tile className="lg:col-span-2" title="One password, sent once" text="It goes only to the address you wrote to. Whoever gets a forwarded link can't open it without the password.">
        <p className="flex gap-2 sm:gap-3">
          {[0, 1, 2, 3, 4].map((dot) => (
            <span key={dot} className="flex size-12 items-center justify-center rounded-xl border border-primary/30 bg-primary/10 shadow-[0_0_30px_-8px_var(--halo)]">
              <span className="size-2.5 rounded-full bg-primary" />
            </span>
          ))}
        </p>
      </Tile>
      <Tile className="lg:col-span-3" title="Files too, up to 5 GB each" text="Send several at once. See who downloaded them, and how often.">
        <ul className="w-full max-w-md space-y-4 text-sm">
          {[['Floor plans.pdf', '18 MB', 1], ['Walkthrough.mp4', '3.2 GB', 0.64]].map(([name, size, done]) => (
            <li key={name} className="space-y-2">
              <span className="flex justify-between gap-4">
                <span className="font-medium">{name}</span><span className="text-muted-foreground">{size}</span>
              </span>
              <span className="block h-1.5 overflow-hidden rounded-full bg-foreground/10">
                <motion.span
                  className="block h-full rounded-full bg-primary"
                  // Never quite empty: something without a size doesn't count as in view.
                  initial={{ width: '2%' }}
                  whileInView={{ width: `${Number(done) * 100}%` }}
                  viewport={{ once: true, amount: 1 }}
                  transition={{ duration: 1.4, ease: [0.2, 0.8, 0.2, 1] }}
                />
              </span>
            </li>
          ))}
        </ul>
      </Tile>
    </section>
  )
}

function Tile({ title, text, className, children }: { title: string; text: string; className?: string; children: ReactNode }) {
  return (
    <motion.div
      className={`surface relative flex flex-col gap-8 overflow-hidden rounded-3xl p-6 sm:p-9 ${className}`}
      initial={{ opacity: 0, y: 40 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.25 }}
      transition={{ duration: 0.7, ease: [0.2, 0.8, 0.2, 1] }}
    >
      {/* Examples of what the app looks like. The text below says the same. */}
      <div aria-hidden="true" className="flex min-h-52 items-center justify-center">{children}</div>
      <div className="mt-auto max-w-md space-y-2">
        <h2 className="text-2xl font-semibold tracking-tight">{title}</h2>
        <p className="text-muted-foreground">{text}</p>
      </div>
    </motion.div>
  )
}
