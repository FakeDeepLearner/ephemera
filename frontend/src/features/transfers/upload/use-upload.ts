import { useEffect, useRef, useState } from 'react'
import type { UploadSession } from './upload'

/** Holds the running upload, and stops it when the page is left. */
export function useUpload() {
  const [session, setSession] = useState<UploadSession | null>(null)
  const isMounted = useRef(false)
  useEffect(() => {
    isMounted.current = true
    return () => void (isMounted.current = false)
  }, [])
  useEffect(() => () => session?.stop(), [session])
  return {
    session,
    begin: (next: UploadSession) => {
      // The answer can arrive after the page was left. Nothing may be sent then, because nobody
      // would see it or could stop it. The transfer stays in the list as "Not sent".
      if (!isMounted.current) return
      setSession(next)
      next.start()
    },
    clear: () => setSession(null),
  }
}
