import { setupServer } from 'msw/node'

/** Fake API. Each test says what it answers with `server.use(...)`. */
export const server = setupServer()
