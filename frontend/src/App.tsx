import { QueryClientProvider } from '@tanstack/react-query'
import { MotionConfig } from 'motion/react'
import { createBrowserRouter, Outlet, RouterProvider, ScrollRestoration } from 'react-router'
import { Toaster } from '@/components/ui/sonner'
import { LoginPage, SignupPage } from '@/features/account/login/AccountPages'
import { NewPasswordPage, RequestResetPage } from '@/features/account/reset/ResetPages'
import { SenderLayout } from '@/features/account/SenderLayout'
import { MessagesPage } from '@/features/messages/list/MessagesPage'
import { NewMessagePage } from '@/features/messages/new/NewMessagePage'
import { OpenMessagePage } from '@/features/messages/open/OpenMessagePage'
import { NewTransferPage } from '@/features/transfers/new/NewTransferPage'
import { OpenTransferPage } from '@/features/transfers/open/OpenTransferPage'
import { TransfersPage } from '@/features/transfers/list/TransfersPage'
import { createQueryClient } from '@/lib/server/query-client'
import { IntroPage } from '@/pages/intro/IntroPage'
import { NotFoundPage } from '@/pages/NotFoundPage'

const queryClient = createQueryClient()

// Emails link to /m, /t and /reset-password, so changing those breaks links already sent.
const routes = [
  { path: '/', element: <IntroPage /> },
  { path: '/login', element: <LoginPage /> },
  { path: '/signup', element: <SignupPage /> },
  { path: '/reset-password', element: <RequestResetPage /> },
  { path: '/reset-password/:key', element: <NewPasswordPage /> },
  // Recipients have no account, so these never ask who is logged in.
  { path: '/m/:recipientId', element: <OpenMessagePage /> },
  { path: '/t/:recipientId', element: <OpenTransferPage /> },
  {
    element: <SenderLayout />,
    children: [
      { path: '/messages', element: <MessagesPage /> },
      { path: '/messages/new', element: <NewMessagePage /> },
      { path: '/transfers', element: <TransfersPage /> },
      { path: '/transfers/new', element: <NewTransferPage /> },
    ],
  },
  { path: '*', element: <NotFoundPage /> },
]
const router = createBrowserRouter([{ element: <><ScrollRestoration /><Outlet /></>, children: routes }])

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="user">
        <RouterProvider router={router} />
      </MotionConfig>
      <Toaster />
    </QueryClientProvider>
  )
}
