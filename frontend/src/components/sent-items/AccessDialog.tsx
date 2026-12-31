import { useState } from 'react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription,
  AlertDialogFooter, AlertDialogHeader, AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Checkbox } from '@/components/ui/checkbox'
import type { Recipient } from '@/lib/server/pages'
import type { Access, Noun, Sent } from '@/lib/access/use-access'
import { Avatar } from '@/components/common/Avatar'

/** Without a recipient it's about the whole message or transfer. */
export interface Question {
  action: 'revoke' | 'restore' | 'delete'
  item: Sent
  recipient?: Recipient
}

interface Answers {
  access: Access
  noun: Noun
  onDelete: (ids: string[]) => void
  onDeleteRecipient: (recipientId: string) => void
}

/** Asks before anything changes who can open something. */
export function AccessDialog({ question, isOpen, onClose, ...answers }: Answers & {
  /** Stays set while the dialog closes, so that its text doesn't vanish early. */
  question: Question | null
  isOpen: boolean
  onClose: () => void
}) {
  return (
    <AlertDialog open={isOpen} onOpenChange={(open) => !open && onClose()}>
      {question && (
        <AlertDialogContent className="bg-card">
          <Body question={question} isOpen={isOpen} {...answers} />
        </AlertDialogContent>
      )}
    </AlertDialog>
  )
}

const others = (count: number) => (count === 1 ? 'The other recipient' : `The other ${count} recipients`)

function Body({ question: { action, item, recipient }, isOpen, access, noun, onDelete, onDeleteRecipient }: Answers & {
  question: Question
  isOpen: boolean
}) {
  // As it was when the question was asked. The answer changes it while the dialog still closes.
  const [{ isWholeRevoked, revokedAlone, candidates }] = useState(() => {
    const isOff = (r: Recipient) => access.isRecipientRevoked(r.recipient_id)
    return {
      isWholeRevoked: access.isRevoked(item),
      revokedAlone: item.recipients.filter(isOff).length,
      // Those whose access this action would change.
      candidates: item.recipients.filter((r) => isOff(r) === (action === 'restore')),
    }
  })
  const [scope, setScope] = useState<'everyone' | 'some'>('everyone')
  const [picked, setPicked] = useState<string[]>([])

  if (action === 'delete') {
    return recipient ? (
      <QuestionText
        title={`Delete ${recipient.destination_email}?`}
        text="They lose access and disappear from this list. This can't be undone. To only block them for now, revoke their access instead."
        label="Delete recipient"
        isDestructive
        isDisabled={!isOpen}
        onConfirm={() => onDeleteRecipient(recipient.recipient_id)}
      />
    ) : (
      <QuestionText
        title={`Delete "${item.name}"?`}
        text={`The ${noun} is gone for good, and all of its recipients lose access. This can't be undone.`}
        label={`Delete ${noun}`}
        isDestructive
        isDisabled={!isOpen}
        onConfirm={() => onDelete([item.id])}
      />
    )
  }

  const verb = action === 'revoke' ? 'Revoke' : 'Restore'
  if (recipient) {
    const rest = item.recipients.length - 1
    return (
      <QuestionText
        title={`${verb} access for ${recipient.destination_email}?`}
        text={
          action === 'revoke'
            ? `Their link stops working. ${rest > 0 ? `Nothing changes for ${others(rest).toLowerCase()}. ` : ''}You can restore it later.`
            : 'Their link and password work again.'
        }
        label={`${verb} access`}
        isDisabled={!isOpen}
        onConfirm={() => access.change(item, action, [recipient.recipient_id])}
      />
    )
  }

  // Restoring people one by one only helps if the whole message isn't revoked as well.
  const needsPicking = action === 'restore' && !isWholeRevoked
  const canChoose = item.recipients.length > 1 && (action === 'revoke' || needsPicking)
  if (!canChoose) {
    return (
      <QuestionText
        title={`${verb} "${item.name}"?`}
        text={
          action === 'revoke'
            ? "The link stops working, even for someone who already has the password. You can restore it later."
            : `The links and passwords work again.${isWholeRevoked && revokedAlone > 0 ? ` ${revokedAlone === 1 ? 'One recipient' : `${revokedAlone} recipients`} you revoked individually will stay revoked.` : ''}`
        }
        label={`${verb} access`}
        isDisabled={!isOpen}
        onConfirm={() => access.change(item, action, needsPicking ? candidates.map((r) => r.recipient_id) : null)}
      />
    )
  }

  const isPicking = needsPicking || scope === 'some'
  return (
    <QuestionText
      title={`${verb} access to "${item.name}"?`}
      text={
        action === 'revoke'
          ? 'The links stop working, even for someone who already has the password. You can restore access later.'
          : 'Choose who can open it again. Their links and passwords still work.'
      }
      label={!isPicking ? `${verb} for everyone` : picked.length > 0 ? `${verb} for ${picked.length === 1 ? '1 person' : `${picked.length} people`}` : `${verb} access`}
      isDisabled={!isOpen || (isPicking && picked.length === 0)}
      onConfirm={() => access.change(item, action, isPicking ? picked : null)}
    >
      {!needsPicking && (
        <fieldset className="grid gap-2 sm:grid-cols-2">
          <legend className="sr-only">Whose access?</legend>
          {([
            ['everyone', 'Everyone', `The whole ${noun}`],
            ['some', 'Only some people', 'The others keep access'],
          ] as const).map(([value, label, hint]) => (
            <label
              key={value}
              className="cursor-pointer rounded-md border p-3 transition-colors hover:bg-accent has-checked:border-primary has-checked:bg-primary/10 has-focus-visible:ring-[3px] has-focus-visible:ring-ring/50"
            >
              <input type="radio" name="scope" className="sr-only" checked={scope === value} onChange={() => setScope(value)} />
              <span className="block text-sm font-medium">{label}</span>
              <span className="block text-sm text-muted-foreground">{hint}</span>
            </label>
          ))}
        </fieldset>
      )}
      {isPicking && (
        <ul className="max-h-64 divide-y overflow-y-auto rounded-md border">
          {candidates.map(({ recipient_id: id, destination_email: email }) => (
            <li key={id}>
              <label className="flex cursor-pointer items-center gap-3 p-3 hover:bg-accent">
                <Checkbox
                  checked={picked.includes(id)}
                  onCheckedChange={(on) => setPicked(on === true ? [...picked, id] : picked.filter((other) => other !== id))}
                />
                <Avatar email={email} className="size-8" />
                <span className="min-w-0 text-sm break-words">{email}</span>
              </label>
            </li>
          ))}
        </ul>
      )}
    </QuestionText>
  )
}

/** The words and buttons of a question, inside an AlertDialogContent. */
export function QuestionText({ title, text, label, isDestructive = false, isDisabled = false, onConfirm, children }: {
  title: string
  text: string
  label: string
  isDestructive?: boolean
  isDisabled?: boolean
  onConfirm: () => void
  children?: React.ReactNode
}) {
  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle className="max-w-full break-words">{title}</AlertDialogTitle>
        <AlertDialogDescription>{text}</AlertDialogDescription>
      </AlertDialogHeader>
      {children}
      <AlertDialogFooter>
        <AlertDialogCancel>Cancel</AlertDialogCancel>
        <AlertDialogAction variant={isDestructive ? 'destructive' : 'default'} disabled={isDisabled} onClick={onConfirm}>
          {label}
        </AlertDialogAction>
      </AlertDialogFooter>
    </>
  )
}
