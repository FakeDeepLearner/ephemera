import { useEffect, useRef } from 'react'
import { toast } from 'sonner'
import { flushDelayedToggles, TOGGLE_DELAY_MS, useDelayedToggle } from './delayed-toggle'
import { errorMessage } from '@/lib/forms/form-errors'
import type { Recipient } from '@/lib/server/pages'

export type Noun = 'message' | 'transfer'

/** What the lists of messages and transfers have in common. */
export interface Sent {
  id: string
  name: string
  createdAt: string
  expiresAt: string
  /** False for a transfer whose files haven't all arrived. */
  isSent: boolean
  revoked: boolean
  recipients: Recipient[]
}

/**
 * Who can open what. A message can be revoked as a whole, or for single recipients. Django
 * keeps those apart, so restoring the message doesn't restore someone who was revoked alone.
 */
export function useAccess({ scope, items, sendItems, sendRecipient, refresh }: {
  scope: Noun
  items: Sent[]
  sendItems: (ids: string[], revoked: boolean, keepalive: boolean) => Promise<unknown>
  /** Flips what is stored. */
  sendRecipient: (id: string, keepalive: boolean) => Promise<unknown>
  refresh: () => Promise<unknown>
}) {
  const onError = (error: unknown) => toast.error("Couldn't change the access", { description: errorMessage(error) })
  const whole = useDelayedToggle({
    scope: `${scope}-revoked`,
    serverValues: new Map(items.map((item) => [item.id, item.revoked])),
    send: sendItems,
    refresh,
    onError,
  })
  const single = useDelayedToggle({
    scope: `${scope}-recipient-revoked`,
    serverValues: new Map(items.flatMap((item) => item.recipients.map((r) => [r.recipient_id, r.revoked]))),
    send: (ids, _value, keepalive) => Promise.all(ids.map((id) => sendRecipient(id, keepalive))),
    refresh,
    onError,
  })

  // Leaving the page sends what's waiting, so there's nothing left to undo.
  const undoToasts = useRef(new Set<string | number>())
  useEffect(() => {
    const toasts = undoToasts.current
    return () => toasts.forEach((id) => toast.dismiss(id))
  }, [])

  function announce(text: string, undo: () => boolean) {
    const id = toast.success(text, {
      duration: Infinity,
      action: {
        label: 'Undo',
        onClick: () => {
          if (!undo()) toast.error("It's too late to undo", { description: 'Change the access again instead.' })
        },
      },
    })
    undoToasts.current.add(id)
    // Not the toast's own timer, which pauses under the mouse while the request doesn't wait.
    setTimeout(() => {
      toast.dismiss(id)
      undoToasts.current.delete(id)
    }, TOGGLE_DELAY_MS - 200)
  }
  const refuse = () => toast.error('Still saving the last change', { description: 'Try again in a moment.' })

  /** Changes whole messages or transfers, with one Undo for all of them. */
  function changeAll(chosen: Sent[], action: 'revoke' | 'restore') {
    const isRevoking = action === 'revoke'
    // Sets the value instead of flipping it, so that asking twice changes nothing.
    const changed = whole.setAll(chosen.map((item) => item.id), isRevoking)
    if (changed.length < chosen.length) refuse()
    if (changed.length === 0) return
    // Restoring the whole item leaves those revoked alone as they are, so not "for everyone".
    const text = changed.length > 1
      ? `${changed.length} ${scope}s ${action}d`
      : isRevoking ? 'Access revoked for everyone' : `${scope === 'message' ? 'Message' : 'Transfer'} restored`
    announce(text, () => whole.setAll(changed, !isRevoking).length === changed.length)
  }

  /** Changes everyone's access at once, or only that of the given recipients. */
  function change(item: Sent, action: 'revoke' | 'restore', recipientIds: string[] | null) {
    if (!recipientIds) return changeAll([item], action)
    const isRevoking = action === 'revoke'
    const changed = recipientIds.filter((id) => single.set(id, isRevoking))
    if (changed.length < recipientIds.length) refuse()
    if (changed.length === 0) return
    announce(
      `Access ${action}d for ${changed.length === 1 ? '1 person' : `${changed.length} people`}`,
      () => changed.map((id) => single.set(id, !isRevoking)).every(Boolean),
    )
  }

  /** Await this before deleting. A request for several items is refused as a whole if one of
      them is gone, and the others would then keep their access. */
  async function sendWaiting() {
    undoToasts.current.forEach((id) => toast.dismiss(id))
    await flushDelayedToggles()
  }

  return {
    isRevoked: (item: Sent) => whole.valueOf(item.id),
    isRecipientRevoked: single.valueOf,
    isBusy: (item: Sent) => whole.isSending(item.id) || item.recipients.some((r) => single.isSending(r.recipient_id)),
    change,
    changeAll,
    sendWaiting,
  }
}
export type Access = ReturnType<typeof useAccess>
