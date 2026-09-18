import type { Metadata } from 'next'

import { ForgotPasswordView } from '@/components/ForgotPasswordView'

export const metadata: Metadata = {
  title: 'Reset password · Citely',
  description: 'Request a link to reset your Citely password.',
}

export default function ForgotPasswordPage() {
  return <ForgotPasswordView />
}
