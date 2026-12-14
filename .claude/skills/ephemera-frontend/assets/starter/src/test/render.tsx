import type { ReactElement } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { Toaster } from '@/components/ui/sonner'
import { createQueryClient } from '@/lib/query-client'

/** Renders a page the way the app does, at `url`, with an empty cache. */
export function renderPage(page: ReactElement, { path = '/', url }: { path?: string; url?: string } = {}) {
  const queryClient = createQueryClient()
  queryClient.setDefaultOptions({ queries: { retry: false } })
  const router = createMemoryRouter([{ path, element: page }], { initialEntries: [url ?? path] })
  return render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
      <Toaster />
    </QueryClientProvider>,
  )
}
