import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterAll, afterEach, beforeAll, vi } from 'vitest'
import { server } from './server'

// jsdom has no matchMedia, which the toaster needs.
vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))

// A request no test prepared for is a mistake, so it fails instead of reaching a real server.
beforeAll(() => server.listen({ onUnhandledFrame: 'error' }))
afterEach(() => {
  cleanup() // Testing Library only does this by itself when Vitest's globals are on.
  server.resetHandlers()
})
afterAll(() => server.close())
