import { useState, type CSSProperties, type PointerEvent, type ReactNode } from 'react'
import { cn } from 'cn'
import { Trash2Icon, UsersRoundIcon } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet'
import { accessState } from '@/lib/access/access-state'
import { formatDate, formatDateTime, isPast } from '@/lib/format'
import type { Recipient } from '@/lib/server/pages'
import type { Access, Noun, Sent } from '@/lib/access/use-access'
import { AccessDialog, type Question } from './AccessDialog'
import { AvatarStack } from '@/components/common/Avatar'
import { BulkActions } from './BulkActions'
import { RecipientList, type CountQuery } from './RecipientList'
import { Shafts } from '@/components/brand/Shafts'
import { StatusBadge } from './StatusBadge'
import { TimeLeft } from './TimeLeft'

const LABELS = { revoke: 'Revoke', restore: 'Restore' }

/** For the spotlight. Straight to the element, because rendering again on every move is slow. */
function followPointer({ currentTarget, clientX, clientY }: PointerEvent<HTMLElement>) {
  const { left, top } = currentTarget.getBoundingClientRect()
  currentTarget.style.setProperty('--x', `${clientX - left}px`)
  currentTarget.style.setProperty('--y', `${clientY - top}px`)
}

/** The sender's messages or transfers as cards, with a panel for the details of one of them. */
export function SentItems({ items, open, onOpen, viewKey, noun, icon, access, countQuery, countNoun, isDeleting, isDeletingRecipient, isLocked = false, onDelete, onDeleteRecipient, renderExtra }: {
  items: Sent[]
  /** The one whose details are shown. It isn't always in the list: a filter can drop it. */
  open: Sent | undefined
  onOpen: (id: string | null) => void
  /** Changes with the page, filter, order and search. The selection doesn't outlive any of them. */
  viewKey: string
  noun: Noun
  icon: ReactNode
  access: Access
  countQuery: CountQuery
  countNoun: 'view' | 'download'
  isDeleting: boolean
  isDeletingRecipient: boolean
  /** Keeps the panel open and shows only `renderExtra`, while an upload runs in it. */
  isLocked?: boolean
  onDelete: (ids: string[]) => void
  onDeleteRecipient: (recipientId: string) => void
  renderExtra?: (item: Sent) => ReactNode
}) {
  const [selection, setSelection] = useState<{ viewKey: string; ids: string[] }>({ viewKey, ids: [] })
  const [question, setQuestion] = useState<Question | null>(null)
  const [isAsking, setIsAsking] = useState(false)
  const select = (ids: string[]) => setSelection({ viewKey, ids })
  if (selection.viewKey !== viewKey) select([])
  const selected = items.filter((item) => selection.viewKey === viewKey && selection.ids.includes(item.id))
  const openState = open && accessState(open, access)
  const ask = (next: Question) => {
    setQuestion(next)
    setIsAsking(true)
  }

  return (
    <>
      <ul aria-label={`Your ${noun}s`} className="grid gap-5 lg:grid-cols-2">
        <AnimatePresence initial={false} mode="popLayout">
          {items.map((item, index) => {
            const state = accessState(item, access)
            const isSelected = selected.includes(item)
            const isOff = (r: Recipient) =>
              state.kind === 'revoked' || state.kind === 'expired' || access.isRecipientRevoked(r.recipient_id)
            const share = item.isSent ? item.recipients.filter((r) => !isOff(r)).length / (item.recipients.length || 1) : 0
            return (
              <motion.li
                key={item.id}
                layout="position"
                // Where a card returns to if it comes back while it's still leaving.
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.94 }}
                transition={{ type: 'spring', bounce: 0.15, duration: 0.5 }}
                onPointerMove={followPointer}
                className={cn(
                  'surface spotlight group relative isolate overflow-hidden rounded-2xl transition-[border-color,box-shadow] duration-500 hover:border-primary/45',
                  state.kind === 'expired' && 'border-dashed shadow-none',
                  isSelected && 'border-solid border-primary shadow-[0_0_0_1px_var(--primary),0_0_50px_-14px_var(--halo)] hover:border-primary',
                )}
              >
                {/* The more of the recipients have access, the more light comes through. */}
                <Shafts share={share} />
                <div className="rise relative flex h-full flex-col gap-6 p-5 sm:p-6" style={{ '--i': index } as CSSProperties}>
                  <div className="flex items-start gap-4 max-sm:flex-wrap">
                    <span
                      className={cn(
                        'flex size-12 shrink-0 items-center justify-center rounded-xl border transition-colors duration-500 [&>svg]:size-5',
                        share > 0
                          ? 'border-primary/40 bg-primary/15 text-primary shadow-[0_0_28px_-4px_var(--halo)]'
                          : 'bg-muted text-muted-foreground',
                      )}
                    >
                      {icon}
                    </span>
                    <div className="min-w-0 flex-1">
                      <button
                        type="button"
                        // The whole card opens the panel. The buttons lie above this.
                        className="block max-w-full truncate rounded-sm text-left text-xl font-semibold tracking-tight outline-none after:absolute after:inset-0 after:rounded-2xl focus-visible:after:ring-[3px] focus-visible:after:ring-ring/60"
                        onClick={() => onOpen(item.id)}
                      >
                        {item.name}
                      </button>
                      <p className="text-sm text-muted-foreground">Created {formatDate(item.createdAt)}</p>
                    </div>
                    {/* Above the name on phones, where both don't fit next to each other. */}
                    <div className="flex items-center justify-between gap-2 max-sm:order-first max-sm:w-full">
                      <StatusBadge state={state} />
                      {/* The label makes the target larger than the box. */}
                      <label className="relative -my-2 -mr-2 cursor-pointer p-2.5">
                        <Checkbox
                          className="block size-5 border-foreground/50 bg-card dark:bg-card"
                          aria-label={`Select ${item.name}`}
                          checked={isSelected}
                          onCheckedChange={(on) => {
                            const others = selected.map(({ id }) => id).filter((id) => id !== item.id)
                            select(on === true ? [...others, item.id] : others)
                          }}
                        />
                      </label>
                    </div>
                  </div>
                  <div className="mt-auto flex items-end justify-between gap-4">
                    <TimeLeft from={item.createdAt} until={item.expiresAt} />
                    <div className="space-y-1.5 text-right">
                      <AvatarStack recipients={item.recipients} isOff={isOff} />
                      <p className="text-xs text-foreground/85">
                        {item.recipients.length === 1 ? '1 recipient' : `${item.recipients.length} recipients`}
                      </p>
                    </div>
                  </div>
                  <div className="-mb-1 flex items-center gap-1 border-t pt-4">
                    {state.action && (
                      <Button
                        variant="outline"
                        size="sm"
                        className="relative"
                        disabled={access.isBusy(item)}
                        aria-label={`${LABELS[state.action]} ${item.name}`}
                        onClick={() => ask({ action: state.action!, item })}
                      >
                        {LABELS[state.action]}
                      </Button>
                    )}
                    <Button variant="ghost" size="sm" className="relative" aria-label={`Manage recipients of ${item.name}`} onClick={() => onOpen(item.id)}>
                      <UsersRoundIcon /> Recipients
                    </Button>
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      className="relative ml-auto text-muted-foreground hover:text-destructive"
                      title="Delete"
                      disabled={isDeleting}
                      aria-label={`Delete ${item.name}`}
                      onClick={() => ask({ action: 'delete', item })}
                    >
                      <Trash2Icon />
                    </Button>
                  </div>
                </div>
              </motion.li>
            )
          })}
        </AnimatePresence>
      </ul>
      <BulkActions
        selected={selected}
        total={items.length}
        noun={noun}
        access={access}
        isDeleting={isDeleting}
        onSelectAll={() => select(items.map((item) => item.id))}
        onClear={() => select([])}
        onDelete={onDelete}
      />

      <Sheet open={!!open} onOpenChange={(isOpen) => !isOpen && !isLocked && onOpen(null)}>
        {open && openState && (
          <SheetContent className="w-full gap-0 overflow-y-auto sm:max-w-lg" showCloseButton={!isLocked}>
            <SheetHeader className="relative shrink-0 gap-3 overflow-hidden border-b bg-card p-6">
              <Shafts
                share={
                  openState.kind === 'active' || openState.kind === 'partial'
                    ? open.recipients.filter((r) => !access.isRecipientRevoked(r.recipient_id)).length / (open.recipients.length || 1)
                    : 0
                }
              />
              <div className="relative"><StatusBadge state={openState} /></div>
              <SheetTitle className="relative pr-8 text-3xl leading-tight tracking-tight break-words">{open.name}</SheetTitle>
              <SheetDescription className="relative text-foreground/85">
                {open.isSent ? 'Created' : 'Not sent yet. Created'} {formatDateTime(open.createdAt)}.{' '}
                {isPast(open.expiresAt) ? 'Expired' : 'Expires'} {formatDateTime(open.expiresAt)}.
              </SheetDescription>
              {!isLocked && openState.action && (
                <Button
                  variant="outline"
                  size="sm"
                  className="relative self-start"
                  disabled={access.isBusy(open)}
                  onClick={() => ask({ action: openState.action!, item: open })}
                >
                  {LABELS[openState.action]} access
                </Button>
              )}
            </SheetHeader>
            <div className="space-y-8 p-6">
              {renderExtra?.(open)}
              {!isLocked && (
                <>
                  <RecipientList
                    item={open}
                    noun={noun}
                    access={access}
                    countQuery={countQuery}
                    countNoun={countNoun}
                    isDeleting={isDeletingRecipient}
                    onAsk={ask}
                  />
                  <Button
                    variant="ghost"
                    className="text-destructive hover:text-destructive"
                    disabled={isDeleting}
                    onClick={() => ask({ action: 'delete', item: open })}
                  >
                    <Trash2Icon /> Delete {noun}
                  </Button>
                </>
              )}
            </div>
          </SheetContent>
        )}
      </Sheet>

      <AccessDialog
        question={question}
        isOpen={isAsking}
        onClose={() => setIsAsking(false)}
        access={access}
        noun={noun}
        onDelete={onDelete}
        onDeleteRecipient={onDeleteRecipient}
      />
    </>
  )
}
