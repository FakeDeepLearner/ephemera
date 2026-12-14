import { StrictMode } from 'react'
import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { flushDelayedToggles, TOGGLE_DELAY_MS, useDelayedToggle } from './delayed-toggle'

const send = vi.fn<(id: string, keepalive: boolean) => Promise<unknown>>()
const refresh = vi.fn<() => Promise<unknown>>()
const onError = vi.fn()

function Row({ revoked }: { revoked: boolean }) {
  const { valueOf, isSending, toggle } = useDelayedToggle({
    scope: 'test',
    serverValues: new Map([['a', revoked]]),
    send,
    refresh,
    onError,
  })
  return (
    <button disabled={isSending('a')} onClick={() => toggle('a')}>
      {valueOf('a') ? 'Restore' : 'Revoke'}
    </button>
  )
}

const row = (revoked = false) => <StrictMode><Row revoked={revoked} /></StrictMode>
// user-event waits between actions, so it has to move the fake clock itself.
const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) })
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))

beforeEach(() => {
  // Testing Library doesn't recognise Vitest's fake clock, so a click would hang on a frozen one.
  vi.useFakeTimers({ shouldAdvanceTime: true })
  send.mockResolvedValue(undefined)
  refresh.mockResolvedValue(undefined)
})

afterEach(async () => {
  await act(() => flushDelayedToggles())
  vi.useRealTimers()
  vi.resetAllMocks()
})

test('shows the new state at once and sends one request after the delay', async () => {
  render(row())
  await user.click(screen.getByRole('button', { name: 'Revoke' }))
  expect(screen.getByRole('button')).toHaveTextContent('Restore')

  // Real time moves the fake clock a little too, so leave some room on slow machines.
  await wait(TOGGLE_DELAY_MS - 1000)
  expect(send).not.toHaveBeenCalled()
  await wait(1000)
  expect(send).toHaveBeenCalledExactlyOnceWith('a', false)
  expect(refresh).toHaveBeenCalledOnce()
})

test('a second click within the delay restores the old state and sends nothing', async () => {
  render(row())
  await user.click(screen.getByRole('button'))
  await wait(4000)
  await user.click(screen.getByRole('button'))
  expect(screen.getByRole('button')).toHaveTextContent('Revoke')

  await wait(TOGGLE_DELAY_MS * 2)
  expect(send).not.toHaveBeenCalled()
})

test('a third click starts a full new delay', async () => {
  render(row())
  await user.click(screen.getByRole('button'))
  await wait(4000)
  await user.click(screen.getByRole('button'))
  await user.click(screen.getByRole('button'))
  await wait(4000)
  expect(send).not.toHaveBeenCalled()
  await wait(1100)
  expect(send).toHaveBeenCalledOnce()
})

test('the button is disabled while the request is on its way', async () => {
  let finish = () => {}
  send.mockReturnValue(new Promise<void>((resolve) => { finish = resolve }))
  render(row())
  await user.click(screen.getByRole('button'))
  await wait(TOGGLE_DELAY_MS)
  expect(screen.getByRole('button')).toBeDisabled()
  await act(async () => finish())
  expect(screen.getByRole('button')).toBeEnabled()
})

test('keeps the new state until the reloaded data has arrived', async () => {
  let arrive = () => {}
  refresh.mockReturnValue(new Promise<void>((resolve) => { arrive = resolve }))
  const { rerender } = render(row())
  await user.click(screen.getByRole('button'))
  await wait(TOGGLE_DELAY_MS)
  expect(screen.getByRole('button')).toHaveTextContent('Restore')
  rerender(row(true))
  expect(screen.getByRole('button')).toHaveTextContent('Restore')
  await act(async () => arrive())
  expect(screen.getByRole('button')).toHaveTextContent('Restore')
})

test('a failed request goes back to the server state and reports the error', async () => {
  const error = new Error('no')
  send.mockRejectedValue(error)
  render(row())
  await user.click(screen.getByRole('button'))
  await wait(TOGGLE_DELAY_MS)
  expect(screen.getByRole('button')).toHaveTextContent('Revoke')
  expect(onError).toHaveBeenCalledExactlyOnceWith(error)
  expect(refresh).toHaveBeenCalledOnce()
})

test('leaving the page inside the app sends the change right away', async () => {
  const { unmount } = render(row())
  await user.click(screen.getByRole('button'))
  unmount()
  expect(send).toHaveBeenCalledExactlyOnceWith('a', false)
  await wait(TOGGLE_DELAY_MS * 2)
  expect(send).toHaveBeenCalledOnce()
})

test('closing the tab sends the change right away, with keepalive', async () => {
  render(row())
  await user.click(screen.getByRole('button'))
  act(() => void window.dispatchEvent(new Event('pagehide')))
  expect(send).toHaveBeenCalledExactlyOnceWith('a', true)
})

test('leaving while the request is on its way does not send it twice', async () => {
  // The endpoint flips the value, so a second request would undo the first.
  let finish = () => {}
  send.mockReturnValue(new Promise<void>((resolve) => { finish = resolve }))
  const { unmount } = render(row())
  await user.click(screen.getByRole('button'))
  await wait(TOGGLE_DELAY_MS)
  act(() => void window.dispatchEvent(new Event('pagehide')))
  unmount()
  await act(async () => finish())
  expect(send).toHaveBeenCalledOnce()
})

test('sends nothing when the server already has the wanted value', async () => {
  const { rerender } = render(row())
  await user.click(screen.getByRole('button'))
  rerender(row(true))
  await wait(TOGGLE_DELAY_MS)
  expect(send).not.toHaveBeenCalled()
  expect(screen.getByRole('button')).toHaveTextContent('Restore')
})
