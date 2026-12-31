import { Link } from 'react-router'
import { Button } from '@/components/ui/button'
import { EnvelopeScene } from '@/components/brand/EnvelopeScene'

/** After something was sent: the envelope closes in front of the sender. */
export function SentScreen({ title, listTo, listLabel, againLabel, onAgain }: {
  title: string
  listTo: string
  listLabel: string
  againLabel: string
  onAgain: () => void
}) {
  return (
    <div className="mx-auto flex max-w-xl flex-col items-center gap-8 py-6 text-center sm:py-12">
      <EnvelopeScene sending className="w-72" />
      <div role="status" className="rise space-y-2" style={{ animationDelay: '1500ms' }}>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">{title}</h1>
        <p className="text-muted-foreground">Each recipient gets an email with their own link.</p>
      </div>
      <div className="flex flex-wrap justify-center gap-2">
        <Button size="lg" asChild><Link to={listTo} viewTransition>{listLabel}</Link></Button>
        <Button size="lg" variant="ghost" onClick={onAgain}>{againLabel}</Button>
      </div>
    </div>
  )
}
