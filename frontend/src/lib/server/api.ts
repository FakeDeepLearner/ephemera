import { z } from 'zod'

// Production builds must set VITE_API_URL, so a missing value fails loudly instead of
// quietly pointing at someone's own machine.
export const API_URL: string =
  import.meta.env.VITE_API_URL ?? (import.meta.env.DEV ? 'http://localhost:8000' : '')
if (!API_URL) throw new Error('VITE_API_URL is not set')

const UNREADABLE = 'Something went wrong on our side. Please try again.'
const TOO_MANY = 'Too many attempts. Wait a few minutes and try again.'
const NOT_FOUND = "This doesn't exist. If you followed a link, check that you copied all of it."
const UNREACHABLE = "Can't reach the server. Check your connection and try again."

/** Any request Django refused, or that never reached it (status 0). */
export class ApiError extends Error {
  readonly status: number
  /** Messages by form path, e.g. { 'recipients.1.destination_email': '...' }. */
  readonly fields: Record<string, string>

  constructor(status: number, message: string, fields: Record<string, string> = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.fields = fields
  }
}

interface Options<T> {
  method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'
  body?: unknown
  headers?: Record<string, string>
  schema?: z.ZodType<T>
  /** Error statuses whose body is a normal answer. allauth uses 401 for "next step". */
  accept?: number[]
  /** Lets the request outlive the page, for changes sent while the tab is closing. */
  keepalive?: boolean
  signal?: AbortSignal
}

/** Calls Django with the session cookie. Returns the checked body, or undefined without a schema. */
export async function api<T = undefined>(path: string, options: Options<T> = {}): Promise<T> {
  const { method = 'GET', body, headers: extraHeaders, schema, accept = [], keepalive, signal } = options

  const headers: Record<string, string> = { Accept: 'application/json', ...extraHeaders }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') {
    // Read on every request: Django replaces the token when someone logs in.
    const token = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1]
    if (token) headers['X-CSRFToken'] = token
  }

  let response: Response
  try {
    response = await fetch(API_URL + path, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'include',
      keepalive,
      signal,
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError(0, UNREACHABLE)
  }

  // Crashes and CSRF refusals come back as HTML, and a 204 has no body at all.
  const isJson = response.headers.get('Content-Type')?.includes('application/json')
  const data: unknown = isJson ? await response.json() : undefined

  if (!response.ok && !accept.includes(response.status)) throw toApiError(response.status, data)
  if (!schema) return undefined as T

  const result = schema.safeParse(data)
  if (!result.success) {
    // Zod names the fields that didn't match but not their values, so nothing private is logged.
    // The query is left out because it can hold what someone searched for.
    console.error(`Unexpected response from ${method} ${path.split('?')[0]}\n${z.prettifyError(result.error)}`)
    throw new ApiError(response.status, UNREADABLE)
  }
  return result.data
}

const allauthErrors = z.object({
  errors: z.array(z.object({ message: z.string(), param: z.string().optional() })),
})
const detailError = z.object({ detail: z.string() })

function toApiError(status: number, data: unknown): ApiError {
  const detail = detailError.safeParse(data)
  if (detail.success) return new ApiError(status, detail.data.detail)

  // allauth limits how often someone can try, and its answer has no message.
  if (status === 429) return new ApiError(status, TOO_MANY)

  // Without a message of its own, such as for an address with a mangled ID.
  if (status === 404) return new ApiError(status, NOT_FOUND)

  const fields: Record<string, string> = {}
  const allauth = allauthErrors.safeParse(data)
  if (allauth.success) {
    for (const { param, message } of allauth.data.errors) fields[param ?? ''] ??= message
  } else if (status === 400) {
    collectFieldErrors(data, [], fields)
  }
  // Errors that belong to no field: allauth's without a param, and DRF's non_field_errors.
  const { '': general, non_field_errors: nonField, ...named } = fields
  const message = general ?? nonField ?? Object.values(named)[0] ?? UNREADABLE
  return new ApiError(status, message, named)
}

/** Flattens DRF's nested errors. Lists come back as arrays or as objects keyed by index. */
function collectFieldErrors(value: unknown, path: string[], fields: Record<string, string>) {
  if (typeof value === 'string') fields[path.join('.')] ??= value
  else if (Array.isArray(value) && typeof value[0] === 'string') fields[path.join('.')] ??= value[0]
  else if (value && typeof value === 'object') {
    for (const [key, child] of Object.entries(value)) collectFieldErrors(child, [...path, key], fields)
  }
}
