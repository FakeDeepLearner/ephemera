import { formatDate, formatTimeLeft, isPast, shareLeft } from '@/lib/format'

/** Runs out like the time it stands for. */
export function TimeLeft({ from, until }: { from: string; until: string }) {
  const isOver = isPast(until)
  return (
    <div className="w-36 space-y-2 sm:w-44">
      <p className={isOver ? 'text-muted-foreground' : 'text-xl font-semibold tracking-tight whitespace-nowrap tabular-nums'}>
        {isOver ? `Ended ${formatDate(until)}` : formatTimeLeft(until)}
      </p>
      <div className="h-1 rounded-full bg-foreground/10">
        {!isOver && (
          <div className="h-full rounded-full bg-primary shadow-[0_0_14px_var(--halo)]" style={{ width: `${shareLeft(from, until) * 100}%` }} />
        )}
      </div>
    </div>
  )
}
