import { Button } from '@/components/ui/button'
import { errorMessage } from '@/lib/forms/form-errors'

export function LoadError({ error, onRetry }: { error: unknown; onRetry: () => unknown }) {
  return (
    <div role="alert" className="space-y-3">
      <p>{errorMessage(error)}</p>
      <Button variant="outline" onClick={() => void onRetry()}>
        Try again
      </Button>
    </div>
  )
}
