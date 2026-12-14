import { act, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { http, HttpResponse } from 'msw'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { API_URL } from '@/lib/api'
import { TOGGLE_DELAY_MS } from '@/lib/delayed-toggle'
import { renderPage } from '@/test/render'
import { server } from '@/test/server'
import { MessagesPage } from './MessagesPage'

const LIST = `${API_URL}/api/email-messages/list/`
const REVOKE = `${API_URL}/api/email-messages/messages/:id/revoke/`
const message = {
  message_id: '7b0c3c1e-0f5e-4c55-9a53-3f1f5a2f8a10',
  title: 'Contract',
  created_at: '2026-12-01T10:00:00Z',
  revoked: false,
  recipients: [],
}
const page = (...results: object[]) => ({ count: results.length, next: null, previous: null, results })

beforeEach(() => {
  // Testing Library doesn't recognise Vitest's fake clock, so a click would hang on a frozen one.
  vi.useFakeTimers({ shouldAdvanceTime: true })
})
afterEach(() => vi.useRealTimers())
const user = userEvent.setup({ advanceTimers: (ms) => vi.advanceTimersByTime(ms) })
const passDelay = () => act(() => vi.advanceTimersByTimeAsync(TOGGLE_DELAY_MS))

test('revoking a message reaches the server once the delay has passed', async () => {
  let revoked = false
  server.use(
    http.get(LIST, () => HttpResponse.json(page({ ...message, revoked }))),
    http.patch(REVOKE, () => {
      revoked = !revoked
      return HttpResponse.json({ message: 'ok' })
    }),
  )
  renderPage(<MessagesPage />)
  await user.click(await screen.findByRole('button', { name: 'Revoke Contract' }))
  expect(screen.getByText('Revoked')).toBeVisible()
  expect(revoked).toBe(false)

  await passDelay()
  await vi.waitFor(() => expect(revoked).toBe(true))
  expect(await screen.findByRole('button', { name: 'Restore Contract' })).toBeEnabled()
})

test('a refused revoke shows the message as active again and says why', async () => {
  server.use(
    http.get(LIST, () => HttpResponse.json(page(message))),
    http.patch(REVOKE, () => HttpResponse.json({ detail: 'Not yours.' }, { status: 404 })),
  )
  renderPage(<MessagesPage />)
  await user.click(await screen.findByRole('button', { name: 'Revoke Contract' }))
  await passDelay()
  expect(await screen.findByText('Not yours.')).toBeVisible()
  expect(screen.getByText('Active')).toBeVisible()
})

test('a list that fails to load offers another try', async () => {
  server.use(
    http.get(LIST, () => new HttpResponse('<h1>Server Error</h1>', { status: 500 }), { once: true }),
    http.get(LIST, () => HttpResponse.json(page(message))),
  )
  renderPage(<MessagesPage />)
  await user.click(await screen.findByRole('button', { name: 'Try again' }))
  expect(await screen.findByText('Contract')).toBeVisible()
})
