import { useParams } from 'react-router'
import { NarrowLayout } from '@/components/layout/NarrowLayout'
import { RecipientGate } from '@/components/recipient/RecipientGate'
import { openMessage, recipientPath } from '@/features/messages/api'

export function OpenMessagePage() {
  const { recipientId = '' } = useParams()
  return (
    <RecipientGate
      // Another link starts from the beginning.
      key={recipientId}
      title="You have received a message"
      path={recipientPath(recipientId)}
      open={(password) => openMessage(recipientId, password)}
    >
      {({ content }) => (
        <NarrowLayout title={content.title} isRevealed>
          <p className="text-lg leading-relaxed break-words whitespace-pre-wrap">{content.content}</p>
        </NarrowLayout>
      )}
    </RecipientGate>
  )
}
