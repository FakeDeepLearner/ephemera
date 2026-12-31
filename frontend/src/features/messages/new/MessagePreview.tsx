import { useState } from 'react'
import { useWatch } from 'react-hook-form'
import { Veil } from '@/components/brand/Veil'
import { Button } from '@/components/ui/button'
import { formatDateTime } from '@/lib/format'
import type { SendingValues } from '@/lib/forms/recipient-form'

/** What a recipient will see, before and after the password. */
export function MessagePreview() {
  const [isLocked, setIsLocked] = useState(false)
  const { title, content, expires_at } = useWatch<{ title: string; content: string } & SendingValues>()
  return (
    <section aria-label="Preview" className="space-y-3 lg:sticky lg:top-24">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-medium text-muted-foreground">What your recipient sees</h2>
        <Button type="button" variant="ghost" size="sm" onClick={() => setIsLocked(!isLocked)}>
          {isLocked ? 'Lift the veil' : 'Show it locked'}
        </Button>
      </div>
      <div className="relative min-h-72 overflow-hidden rounded-2xl border bg-card p-6 shadow-lift">
        <p className="text-xl font-semibold tracking-tight break-words">
          {title || <span className="text-muted-foreground">Your title</span>}
        </p>
        <p className="mt-4 max-h-80 overflow-y-auto leading-relaxed break-words whitespace-pre-wrap">
          {content || <span className="text-muted-foreground">Your message appears here as you write it.</span>}
        </p>
        <Veil closed={isLocked} strips={12} />
      </div>
      <p className="text-sm text-muted-foreground">Opens only with the password, {expires_at ? `until ${formatDateTime(expires_at)}` : 'for 24 hours after sending'}.</p>
    </section>
  )
}
