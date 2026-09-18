import { Suspense } from 'react'
import type { Metadata } from 'next'

import { ChatWorkspaceView } from '@/components/WorkbenchView'

export const metadata: Metadata = {
  title: 'Chat · Citely',
  description: 'Ingest a document and ask questions, grounded in its own text and cited by page.',
}

export default function WorkbenchPage() {
  // useSearchParams needs a Suspense boundary in a statically exported app.
  return (
    <Suspense fallback={null}>
      <ChatWorkspaceView />
    </Suspense>
  )
}
