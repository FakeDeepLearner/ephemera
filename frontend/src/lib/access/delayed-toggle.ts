import { useCallback, useEffect, useRef, useSyncExternalStore } from 'react'

/** How long a second click can still cancel the change. */
export const TOGGLE_DELAY_MS = 5000

interface Change {
  id: string
  target: boolean
  /** Changes made together are sent together. */
  batch: symbol
  /** Resolves when the request is answered and the data reloaded. Null while waiting. */
  sending: Promise<void> | null
  timer: ReturnType<typeof setTimeout>
  serverValue: () => boolean | undefined
  send: (ids: string[], value: boolean, keepalive: boolean) => Promise<unknown>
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

/** Sends a change, along with whatever is still waiting of its batch. */
function commit(key: string, keepalive = false): Promise<void> {
  const change = changes.get(key)
  if (!change) return Promise.resolve()
  if (change.sending) return change.sending
  const batch = [...changes].filter(([, other]) => other.batch === change.batch && !other.sending)
  batch.forEach(([, { timer }]) => clearTimeout(timer))
  const sending = deliver(change, batch, keepalive)
  batch.forEach(([other, waiting]) => update(other, { ...waiting, sending }))
  return sending
}

async function deliver({ target, send, refresh, onError }: Change, batch: [string, Change][], keepalive: boolean) {
  try {
    // Some endpoints flip whatever is stored. If the server already has the wanted value, for
    // example from another tab, sending would undo it.
    const ids = batch.filter(([, { serverValue }]) => serverValue() !== target).map(([, { id }]) => id)
    if (ids.length > 0) await send(ids, target, keepalive)
  } catch (error) {
    onError(error)
  }
  // Also after a failure: the request may have arrived even though the answer didn't.
  try {
    await refresh()
  } finally {
    batch.forEach(([key]) => update(key, null))
  }
}

/** Sends every waiting change now. Await it before logging out, while the session still works. */
export async function flushDelayedToggles(keepalive = false) {
  await Promise.allSettled([...changes.keys()].map((key) => commit(key, keepalive)))
}

window.addEventListener('pagehide', () => void flushDelayedToggles(true))

interface Options {
  /** Unique per kind of switch, e.g. 'message-revoked'. */
  scope: string
  /** What the server last said, by row ID. */
  serverValues: ReadonlyMap<string, boolean>
  /** Must not retry: if the endpoint flips the value, a second call would flip it back. */
  send: (ids: string[], value: boolean, keepalive: boolean) => Promise<unknown>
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
  // Also of rows that a filter or another page has hidden since. Undo has to work for them too.
  const known = useRef(new Map<string, boolean>())
  useEffect(() => {
    latest.current = options
    options.serverValues.forEach((value, id) => known.current.set(id, value))
  })

  useEffect(
    () => () => {
      for (const key of changes.keys()) if (key.startsWith(`${scope}:`)) void commit(key)
    },
    [scope],
  )

  /** Sets the rows to one value, as one change. Returns those it could: not while a request for
      a row is on its way. Going back to the server's value cancels what was waiting. */
  const setAll = useCallback(
    (ids: string[], value: boolean) => {
      const batch = Symbol()
      return ids.filter((id) => {
        const key = `${scope}:${id}`
        const waiting = changes.get(key)
        if (waiting?.sending) return false
        if ((waiting?.target ?? known.current.get(id) ?? false) === value) return true
        if (waiting) {
          clearTimeout(waiting.timer)
          update(key, null)
          return true
        }
        update(key, {
          id,
          target: value,
          batch,
          sending: null,
          timer: setTimeout(() => void commit(key), TOGGLE_DELAY_MS),
          serverValue: () => known.current.get(id),
          send: (...change) => latest.current.send(...change),
          refresh: () => latest.current.refresh(),
          onError: (error) => latest.current.onError(error),
        })
        return true
      })
    },
    [scope],
  )
  /** Goes to a known value. False while a request is on its way. */
  const set = useCallback((id: string, value: boolean) => setAll([id], value).length === 1, [setAll])
  const toggle = useCallback(
    (id: string) => void set(id, !(changes.get(`${scope}:${id}`)?.target ?? known.current.get(id) ?? false)),
    [scope, set],
  )

  return {
    /** The value to show: the waiting change if there is one, otherwise the server's. */
    valueOf: (id: string) => current.get(`${scope}:${id}`)?.target ?? serverValues.get(id) ?? false,
    /** True while the request is on its way. Disable the button then. */
    isSending: (id: string) => current.get(`${scope}:${id}`)?.sending != null,
    toggle,
    set,
    setAll,
  }
}
