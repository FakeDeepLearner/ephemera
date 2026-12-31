import { useState } from 'react'
import { Trash2Icon, XIcon } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import { AlertDialog, AlertDialogContent } from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { accessState } from '@/lib/access/access-state'
import type { Access, Noun, Sent } from '@/lib/access/use-access'
import { QuestionText } from './AccessDialog'

type Action = 'revoke' | 'restore' | 'delete'
interface BulkQuestion {
  action: Action
  items: Sent[]
  /** How many of the selected items the action leaves as they are. */
  skipped: number
}

const TITLES: Record<Action, string> = { revoke: 'Revoke', restore: 'Restore', delete: 'Delete' }

/** The bar for everything that is selected. It asks once, and names what is affected. */
export function BulkActions({ selected, total, noun, access, isDeleting, onSelectAll, onClear, onDelete }: {
  selected: Sent[]
  /** How many could be selected on this page. */
  total: number
  noun: Noun
  access: Access
  isDeleting: boolean
  onSelectAll: () => void
  onClear: () => void
  onDelete: (ids: string[]) => void
}) {
  const [question, setQuestion] = useState<BulkQuestion | null>(null)
  const [isAsking, setIsAsking] = useState(false)
  const affected: Record<Action, Sent[]> = {
    revoke: selected.filter((item) => accessState(item, access).action === 'revoke'),
    // Not those whose recipients were all revoked one by one: this only restores whole items.
    restore: selected.filter((item) => accessState(item, access).action === 'restore' && access.isRevoked(item)),
    delete: selected,
  }
  const count = (items: number) => (items === 1 ? `1 ${noun}` : `${items} ${noun}s`)
  const ask = (action: Action) => {
    setQuestion({ action, items: affected[action], skipped: selected.length - affected[action].length })
    setIsAsking(true)
  }

  function confirm({ action, items }: BulkQuestion) {
    if (action === 'delete') onDelete(items.map((item) => item.id))
    else access.changeAll(items, action)
    // The bar would cover the Undo on a phone.
    onClear()
  }

  return (
    <>
      <AnimatePresence>
        {selected.length > 0 && (
          <motion.div
            role="region"
            aria-label={`Selected ${noun}s`}
            initial={{ opacity: 0, y: 40 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 40 }}
            transition={{ type: 'spring', bounce: 0.2, duration: 0.45 }}
            className="sticky bottom-4 z-30 mx-auto flex w-fit max-w-full flex-wrap items-center justify-center gap-x-4 gap-y-2 rounded-2xl border border-primary/40 bg-popover px-4 py-3 shadow-lift"
          >
            <p aria-live="polite" className="text-sm font-medium">{selected.length} selected</p>
            {selected.length < total && (
              <Button variant="link" size="sm" className="h-auto p-0" onClick={onSelectAll}>Select all {total} on this page</Button>
            )}
            <div className="flex items-center gap-1.5">
              {affected.revoke.length > 0 && <Button size="sm" variant="outline" onClick={() => ask('revoke')}>Revoke</Button>}
              {affected.restore.length > 0 && <Button size="sm" variant="outline" onClick={() => ask('restore')}>Restore</Button>}
              <Button size="sm" variant="ghost" className="text-destructive hover:text-destructive" disabled={isDeleting} onClick={() => ask('delete')}>
                <Trash2Icon /> Delete
              </Button>
              <Button size="icon-sm" variant="ghost" aria-label="Clear the selection" onClick={onClear}><XIcon /></Button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      <AlertDialog open={isAsking} onOpenChange={setIsAsking}>
        {question && (
          <AlertDialogContent className="bg-card">
            <QuestionText
              title={`${TITLES[question.action]} ${count(question.items.length)}?`}
              text={describe(question, noun)}
              label={`${TITLES[question.action]} ${count(question.items.length)}`}
              isDestructive={question.action === 'delete'}
              isDisabled={!isAsking}
              onConfirm={() => confirm(question)}
            >
              <ul className="max-h-48 divide-y overflow-y-auto rounded-md border text-sm">
                {question.items.map((item) => <li key={item.id} className="p-3 break-words">{item.name}</li>)}
              </ul>
              {question.skipped > 0 && (
                <p className="text-sm text-muted-foreground">
                  {question.skipped === 1 ? '1 other selected' : `${question.skipped} others selected`}
                  {question.action === 'revoke'
                    ? ' can’t be revoked now, so nothing changes there.'
                    : ` can’t be restored here, so nothing changes there. If you revoked the recipients one by one, restore them on the ${noun} itself.`}
                </p>
              )}
            </QuestionText>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}

function describe({ action, items }: BulkQuestion, noun: Noun): string {
  if (action === 'revoke') return 'The links stop working, even for someone who already has the password. You can restore access later.'
  if (action === 'restore') return 'The links and passwords work again. Recipients you revoked individually stay revoked.'
  return `${items.length === 1 ? `The ${noun} is` : `These ${noun}s are`} gone for good, and all recipients lose access. This can't be undone.`
}
