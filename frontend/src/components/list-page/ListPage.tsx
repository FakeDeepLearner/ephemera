import { useEffect, type ReactNode } from 'react'
import { cn } from 'cn'
import type { UseQueryResult } from '@tanstack/react-query'
import { PlusIcon, SearchXIcon } from 'lucide-react'
import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { ApiError } from '@/lib/server/api'
import type { ListState } from '@/lib/list/list-view'
import type { Overview } from '@/lib/server/pages'
import type { Noun } from '@/lib/access/use-access'
import { EnvelopeScene } from '@/components/brand/EnvelopeScene'
import { ListControls } from './ListControls'
import { LoadError } from '@/components/common/LoadError'
import { OverviewStrip } from './OverviewStrip'
import { Shafts } from '@/components/brand/Shafts'

interface Page {
  count: number
  next: string | null
  previous: string | null
}

/** A sender's list, with its numbers, search and filters, its loading, failed and empty states,
    and the buttons between pages. */
export function ListPage({ title, intro, noun, newTo, empty, emptyHint, query, overview, list, children }: {
  title: string
  intro: string
  noun: Noun
  newTo: string
  empty: string
  emptyHint: string
  query: UseQueryResult<Page>
  /** Undefined until it has loaded. The list works without it. */
  overview: Overview | undefined
  list: ListState
  children: ReactNode
}) {
  const { data, error, isPending, isPlaceholderData, refetch } = query
  const { page, setPage } = list
  const newLabel = `New ${noun}`
  // What is shown while the next view loads says nothing about that view.
  const isEmpty = data?.count === 0 && !isPlaceholderData && !list.isNarrowed
  // The last page can disappear, for example when everything on it was revoked while only the
  // active ones are shown.
  const isBeyondEnd = error instanceof ApiError && error.status === 404 && page > 1
  // Keeps the old list until then, because an upload can be running in its panel.
  const isWaiting = isPending || (isBeyondEnd && !data) || (data?.count === 0 && isPlaceholderData)
  useEffect(() => {
    if (isBeyondEnd) setPage(1, { replace: true })
  })

  return (
    <section className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1">
          <h1 className="text-4xl font-semibold tracking-tighter sm:text-6xl">{title}</h1>
          <p className="text-lg text-muted-foreground">{intro}</p>
        </div>
        {!isEmpty && <Button size="lg" asChild><Link to={newTo} viewTransition><PlusIcon /> {newLabel}</Link></Button>}
      </div>
      {!isEmpty && (
        <div className="space-y-4">
          <OverviewStrip overview={overview} list={list} noun={noun} />
          <ListControls list={list} noun={noun} />
          <p role="status" className={cn('text-sm text-muted-foreground', !list.isNarrowed && 'sr-only')}>
            {list.isNarrowed && data && !isPlaceholderData && (
              <>
                {data.count === 1 ? `1 ${noun} found` : `${data.count} ${noun}s found`}
                {data.count > 0 && <Button variant="link" size="sm" className="ml-1" onClick={list.clear}>Show all</Button>}
              </>
            )}
          </p>
        </div>
      )}
      {isWaiting ? (
        <div className="grid gap-5 lg:grid-cols-2" aria-label={`Loading ${title.toLowerCase()}`}>
          {[1, 2, 3, 4].map((row) => <Skeleton key={row} className="h-60 w-full rounded-2xl" />)}
        </div>
      ) : !data ? (
        <LoadError error={error} onRetry={refetch} />
      ) : isEmpty ? (
        <div className="rise surface relative flex flex-col items-center gap-6 overflow-hidden rounded-2xl px-6 py-20 text-center">
          <Shafts share={1} />
          <EnvelopeScene className="relative w-72" />
          <div className="relative max-w-sm space-y-2">
            <h2 className="text-2xl font-semibold tracking-tight">{empty}</h2>
            <p className="text-muted-foreground">{emptyHint}</p>
          </div>
          <Button size="lg" className="relative" asChild><Link to={newTo} viewTransition><PlusIcon /> {newLabel}</Link></Button>
        </div>
      ) : (
        <>
          {data.count === 0 && (
            <div className="rise surface flex flex-col items-center gap-4 rounded-2xl px-6 py-16 text-center">
              <SearchXIcon className="size-8 text-muted-foreground" />
              <h2 className="text-xl font-semibold tracking-tight">Nothing matches</h2>
              <Button variant="outline" onClick={list.clear}>Show all {noun}s</Button>
            </div>
          )}
          {/* Also around an empty list, because a panel can still be open. */}
          <div aria-busy={isPlaceholderData} className={cn('space-y-8 transition-opacity duration-300', isPlaceholderData && 'opacity-55')}>
            {children}
          </div>
          {(data.previous || data.next) && (
            <nav aria-label="Pages" className="flex items-center justify-end gap-2">
              <Button variant="outline" disabled={!data.previous} onClick={() => setPage(page - 1)}>Previous</Button>
              <Button variant="outline" disabled={!data.next} onClick={() => setPage(page + 1)}>Next</Button>
            </nav>
          )}
        </>
      )}
    </section>
  )
}
