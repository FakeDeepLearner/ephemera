import { useCallback, useEffect, useRef, useSyncExternalStore } from 'react'

/** How long a second click can still cancel the change. */
export const TOGGLE_DELAY_MS = 5000

interface Change {
  target: boolean
  sending: boolean
  timer: ReturnType<typeof setTimeout>
  serverValue: () => boolean | undefined
  send: (keepalive: boolean) => Promise<unknown>
  refresh: () => Promise<unknown>
  onError: (error: unknown) => void
}

// Lives outside React, so a waiting change survives re-renders and leaving the page.
// The map is replaced on every change, which is how React notices.
let changes: ReadonlyMap<string, Change> = new Map()
const listeners = new Set<() => void>()

function update(key: string, change: Change | null) {
  const next = new Map(changes)
  if (change) next.set(key, change)
  else next.delete(key)
  changes = next
  listeners.forEach((listener) => listener())
}

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

async function commit(key: string, keepalive = false) {
  const change = changes.get(key)
  if (!change || change.sending) return
  clearTimeout(change.timer)
  update(key, { ...change, sending: true })
  try {
    // The endpoint flips whatever is stored. If the server already has the wanted value,
    // for example from another tab, sending would undo it.
    if (change.serverValue() !== change.target) await change.send(keepalive)
  } catch (error) {
    change.onError(error)
  }
  // Also after a failure: the request may have arrived even though the answer didn't.
  try {
    await change.refresh()
  } finally {
    update(key, null)
  }
}

/** Sends every waiting change now. Await it before logging out, while the session still works. */
export async function flushDelayedToggles(keepalive = false) {
  await Promise.all([...changes.keys()].map((key) => commit(key, keepalive)))
}

window.addEventListener('pagehide', () => void flushDelayedToggles(true))

interface Options {
  /** Unique per kind of switch, e.g. 'message-revoked'. */
  scope: string
  /** What the server last said, by row ID. */
  serverValues: ReadonlyMap<string, boolean>
  /** Calls the toggle endpoint. Must not retry: a second call would flip the value back. */
  send: (id: string, keepalive: boolean) => Promise<unknown>
  /** Reloads the data and resolves once it has arrived. */
  refresh: () => Promise<unknown>
  onError: (error: unknown) => void
}

/**
 * For a button that flips one value. The screen changes at once, and the request goes out
 * after 5 seconds. Clicking again before that cancels it, and nothing is sent. Leaving the
 * page sends it right away.
 */
export function useDelayedToggle(options: Options) {
  const { scope, serverValues } = options
  const current = useSyncExternalStore(subscribe, () => changes)
  const latest = useRef(options)
  useEffect(() => {
    latest.current = options
  })

  useEffect(
    () => () => {
      for (const key of changes.keys()) if (key.startsWith(`${scope}:`)) void commit(key)
    },
    [scope],
  )

  const toggle = useCallback(
    (id: string) => {
      const key = `${scope}:${id}`
      const waiting = changes.get(key)
      if (waiting?.sending) return
      if (waiting) {
        clearTimeout(waiting.timer)
        update(key, null)
        return
      }
      update(key, {
        target: !latest.current.serverValues.get(id),
        sending: false,
        timer: setTimeout(() => void commit(key), TOGGLE_DELAY_MS),
        serverValue: () => latest.current.serverValues.get(id),
        send: (keepalive) => latest.current.send(id, keepalive),
        refresh: () => latest.current.refresh(),
        onError: (error) => latest.current.onError(error),
      })
    },
    [scope],
  )

  return {
    /** The value to show: the waiting change if there is one, otherwise the server's. */
    valueOf: (id: string) => current.get(`${scope}:${id}`)?.target ?? serverValues.get(id) ?? false,
    /** True while the request is on its way. Disable the button then. */
    isSending: (id: string) => current.get(`${scope}:${id}`)?.sending ?? false,
    toggle,
  }
}
