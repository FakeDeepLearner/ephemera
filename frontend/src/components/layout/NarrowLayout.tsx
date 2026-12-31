import type { ReactNode } from 'react'
import { Link } from 'react-router'
import { Logo } from '@/components/brand/Logo'
import { ThemeSwitch } from './ThemeSwitch'
import { Veil } from '@/components/brand/Veil'

/** What recipients see: one card under the logo. The logo isn't a link, because the start page
    has nothing for them. */
export function NarrowLayout({ title, visual, isRevealed = false, children }: {
  title: string
  visual?: ReactNode
  /** Lifts the veil off the card once, for what was hidden until now. */
  isRevealed?: boolean
  children: ReactNode
}) {
  return (
    <div className="backdrop flex min-h-svh flex-col items-center px-4 py-8 sm:py-14">
      <header className="mb-8 flex w-full max-w-xl items-center justify-between sm:mb-12"><Logo /><ThemeSwitch /></header>
      <main className="rise relative w-full max-w-xl surface overflow-hidden rounded-2xl">
        {visual && <div className="flex justify-center border-b bg-primary/8 pt-8 pb-6">{visual}</div>}
        <div className="space-y-6 p-6 sm:p-10">
          <h1 className="text-2xl font-semibold tracking-tight break-words sm:text-3xl">{title}</h1>
          {children}
        </div>
        {isRevealed && <Veil lifting strips={12} />}
      </main>
    </div>
  )
}

/** Account forms, centred on the page without a card. The logo leads back to the start page. */
export function AccountLayout({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="backdrop flex min-h-svh flex-col px-4 py-8 sm:px-10">
      <header className="flex items-center justify-between">
        <Link to="/" viewTransition className="inline-block rounded-md"><Logo /></Link>
        <ThemeSwitch />
      </header>
      <main className="rise mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-6 py-10">
        <h1 className="text-3xl font-semibold tracking-tight">{title}</h1>
        {children}
      </main>
    </div>
  )
}
