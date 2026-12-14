import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useSearchParams } from 'react-router'
import { toast } from 'sonner'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { useDelayedToggle } from '@/lib/delayed-toggle'
import { messageKeys, messageListQuery, toggleMessageRevoked } from './api'

export function MessagesPage() {
  const [params, setParams] = useSearchParams()
  const page = Number(params.get('page')) || 1
  const queryClient = useQueryClient()
  const { data, error, isPending, refetch } = useQuery(messageListQuery(page))
  const messages = data?.results ?? []

  const revoked = useDelayedToggle({
    scope: 'message-revoked',
    serverValues: new Map(messages.map((m) => [m.message_id, m.revoked])),
    send: toggleMessageRevoked,
    refresh: () => queryClient.invalidateQueries({ queryKey: messageKeys.all }),
    onError: (e) => toast.error("Couldn't change the message", { description: (e as Error).message }),
  })

  return (
    <section className="space-y-4">
      <h1 className="text-xl font-semibold">Messages</h1>
      {isPending ? (
        <Skeleton className="h-64 w-full" aria-label="Loading messages" />
      ) : !data ? (
        <div role="alert" className="space-y-3">
          <p>{error.message}</p>
          <Button variant="outline" onClick={() => void refetch()}>Try again</Button>
        </div>
      ) : data.count === 0 ? (
        <p className="text-muted-foreground">You haven't sent any messages yet.</p>
      ) : (
        <>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Title</TableHead>
                <TableHead>Recipients</TableHead>
                <TableHead>Sent</TableHead>
                <TableHead>Status</TableHead>
                <TableHead><span className="sr-only">Actions</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {messages.map(({ message_id: id, title, recipients, created_at }) => (
                <TableRow key={id}>
                  <TableCell className="font-medium">{title}</TableCell>
                  <TableCell>{recipients.length}</TableCell>
                  <TableCell>{new Date(created_at).toLocaleDateString()}</TableCell>
                  <TableCell>
                    <Badge variant={revoked.valueOf(id) ? 'secondary' : 'outline'}>
                      {revoked.valueOf(id) ? 'Revoked' : 'Active'}
                    </Badge>
                  </TableCell>
                  <TableCell className="text-right">
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={revoked.isSending(id)}
                      onClick={() => revoked.toggle(id)}
                      aria-label={`${revoked.valueOf(id) ? 'Restore' : 'Revoke'} ${title}`}
                    >
                      {revoked.valueOf(id) ? 'Restore' : 'Revoke'}
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          <nav aria-label="Pages" className="flex justify-end gap-2">
            <Button variant="outline" disabled={!data.previous} onClick={() => setParams({ page: `${page - 1}` })}>
              Previous
            </Button>
            <Button variant="outline" disabled={!data.next} onClick={() => setParams({ page: `${page + 1}` })}>
              Next
            </Button>
          </nav>
        </>
      )}
    </section>
  )
}
