import { useEffect } from 'react'
import { cn } from 'cn'
import { animate, motion, useMotionValue, useReducedMotion, useTransform } from 'motion/react'
import type { ListState } from '@/lib/list/list-view'
import type { Overview } from '@/lib/server/pages'
import { filterLabel } from '@/lib/list/filter-labels'
import type { Noun } from '@/lib/access/use-access'

const TILES: (keyof Overview)[] = ['active', 'expiring_soon', 'never_opened', 'opened_recently']

/** The numbers above a list. Choosing one shows the items it counted, and again shows everything. */
export function OverviewStrip({ overview, list, noun }: { overview: Overview | undefined; list: ListState; noun: Noun }) {
  return (
    <div role="group" aria-label="Overview" className="grid grid-cols-2 gap-3 lg:grid-cols-4 lg:gap-4">
      {TILES.map((name) => {
        const isChosen = list.filter === name
        return (
          <button
            key={name}
            type="button"
            aria-pressed={isChosen}
            onClick={() => list.setFilter(isChosen ? null : name)}
            className={cn(
              'surface flex flex-col gap-3 rounded-2xl p-4 text-left transition-[border-color,box-shadow] duration-300 outline-none hover:border-primary/45 focus-visible:ring-[3px] focus-visible:ring-ring/60 sm:p-5',
              isChosen && 'border-primary shadow-[inset_0_1px_0_var(--edge),0_0_44px_-12px_var(--halo)] hover:border-primary',
            )}
          >
            <span className="text-4xl leading-none font-semibold tracking-tighter sm:text-5xl">
              {overview ? <CountUp to={overview[name]} /> : '–'}
            </span>
            <span className="text-sm text-muted-foreground">{filterLabel(name, noun)}</span>
          </button>
        )
      })}
    </div>
  )
}

function CountUp({ to }: { to: number }) {
  const isReduced = useReducedMotion()
  const value = useMotionValue(isReduced ? to : 0)
  const shown = useTransform(value, (current) => `${Math.round(current)}`)
  useEffect(() => {
    const { stop } = animate(value, to, { duration: isReduced ? 0 : 0.9, ease: [0.16, 1, 0.3, 1] })
    return stop
  }, [value, to, isReduced])
  return <motion.span>{shown}</motion.span>
}
