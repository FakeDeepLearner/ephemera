import { afterEach, expect, test, vi } from 'vitest'
import { z } from 'zod'
import { api, ApiError } from './api'

function answer(status: number, body?: unknown) {
  const response = body === undefined
    ? new Response(status === 204 ? null : '<h1>Server Error</h1>', { status, headers: { 'Content-Type': 'text/html' } })
    : new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue(response)
}
const failure = (promise: Promise<unknown>) => promise.then(() => { throw new Error('should fail') }, (e: ApiError) => e)

afterEach(() => {
  vi.restoreAllMocks()
  document.cookie = 'csrftoken=; max-age=0'
})

test('sends the session cookie and the current CSRF token', async () => {
  document.cookie = 'csrftoken=first'
  const fetch = answer(204)
  await api('/x/', { method: 'PATCH' })
  document.cookie = 'csrftoken=second'
  await api('/x/', { method: 'PATCH' })
  expect(fetch.mock.calls.map(([, init]) => init)).toMatchObject([
    { credentials: 'include', headers: { 'X-CSRFToken': 'first' } },
    { credentials: 'include', headers: { 'X-CSRFToken': 'second' } },
  ])
})

test('returns the checked body', async () => {
  answer(200, { title: 'Hi', extra: 1 })
  await expect(api('/x/', { schema: z.object({ title: z.string() }) })).resolves.toEqual({ title: 'Hi' })
})

test('refuses a body that does not match, without logging its values', async () => {
  const log = vi.spyOn(console, 'error').mockImplementation(() => {})
  answer(200, { title: 12345 })
  const error = await failure(api('/x/', { schema: z.object({ title: z.string() }) }))
  expect(error).toBeInstanceOf(ApiError)
  expect(log.mock.calls[0][0]).toContain('title')
  expect(log.mock.calls[0][0]).not.toContain('12345')
})

test.each([
  ['detail', 403, { detail: 'Revoked.' }, 'Revoked.', {}],
  ['nested errors keyed by index', 400, { recipients: { 1: { destination_email: ['Bad email.'] } } }, 'Bad email.', { 'recipients.1.destination_email': 'Bad email.' }],
  ['nested errors in an array', 400, { recipients: [{}, { destination_email: ['Bad email.'] }] }, 'Bad email.', { 'recipients.1.destination_email': 'Bad email.' }],
  ['non_field_errors', 400, { non_field_errors: ['No.'] }, 'No.', {}],
  ['allauth field', 400, { status: 400, errors: [{ message: 'Incorrect code.', code: 'incorrect_code', param: 'code' }] }, 'Incorrect code.', { code: 'Incorrect code.' }],
  ['allauth general', 400, { status: 400, errors: [{ message: 'No.', code: 'x' }] }, 'No.', {}],
  ['HTML page', 500, undefined, 'Something went wrong on our side. Please try again.', {}],
])('turns %s into an ApiError', async (_name, status, body, message, fields) => {
  answer(status, body)
  expect(await failure(api('/x/'))).toMatchObject({ status, message, fields })
})

test('reads an accepted error status as an answer', async () => {
  answer(401, { status: 401 })
  await expect(api('/x/', { accept: [401], schema: z.object({ status: z.number() }) })).resolves.toEqual({ status: 401 })
})

test('reports an unreachable server as status 0', async () => {
  vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'))
  expect(await failure(api('/x/'))).toMatchObject({ status: 0 })
})
