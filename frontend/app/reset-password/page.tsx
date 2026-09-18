import { Suspense } from 'react'
import type { Metadata } from 'next'

import { ResetPasswordView } from '@/components/ResetPasswordView'

export const metadata: Metadata = {
  title: 'Set a new password · Citely',
  description: 'Choose a new password for your Citely account.',
}

export default function ResetPasswordPage() {
  // useSearchParams needs a Suspense boundary in a statically exported app.
  return (
    <Suspense fallback={null}>
      <ResetPasswordView />
    </Suspense>
  )
}
