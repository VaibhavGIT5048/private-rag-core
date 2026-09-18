'use client'

// Requests a password-reset email. The backend gives the same response
// whether or not the account exists (and whether it's OAuth-only) — this
// view must not imply otherwise, or it becomes an email-enumeration oracle.

import { useCallback, useState } from 'react'
import Link from 'next/link'

import { formatApiError } from '@/lib/apiError'
import { requestPasswordReset } from '@/services/api'
import { Button, Panel, PanelHeader, Spinner } from '@/components/ui'

const fieldStyle = {
  color: 'var(--ink)',
  background: 'var(--chip-bg)',
  border: 'var(--brd-w) solid var(--brd)',
  borderRadius: 'var(--r-sm)',
} as const

export function ForgotPasswordView() {
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [sent, setSent] = useState(false)

  const submit = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault()
      if (busy || !email) return
      setError(null)
      setBusy(true)
      try {
        await requestPasswordReset(email.trim())
        setSent(true)
      } catch (err) {
        setError(formatApiError(err, 'Could not send the reset email.'))
      } finally {
        setBusy(false)
      }
    },
    [busy, email],
  )

  return (
    <main className="mx-auto w-full max-w-[420px] px-6 py-16">
      <span className="mb-3 block text-[10px] font-extrabold uppercase tracking-[0.12em]" style={{ color: 'var(--accent)' }}>
        FORGOT PASSWORD.
      </span>
      <h1 className="font-semibold" style={{ fontSize: 32, lineHeight: 1.12, letterSpacing: '-0.02em', color: 'var(--ink)' }}>
        Reset your password.
      </h1>
      <p className="mt-3 text-[14px] leading-[1.65] opacity-70">
        Enter the email address on your account and, if it can be reset, we&rsquo;ll send a link to
        set a new password.
      </p>

      <Panel className="mt-6">
        <PanelHeader title="Email address" />
        {sent ? (
          <div className="grid gap-3 p-5 text-[14px] leading-[1.6]">
            <p>
              If that account exists, a password reset email has been sent to{' '}
              <strong>{email}</strong>. The link expires in 10 minutes.
            </p>
            <div>
              <Link href="/signin" className="text-[13px] font-extrabold" style={{ color: 'var(--accent-hi)' }}>
                Back to sign in
              </Link>
            </div>
          </div>
        ) : (
          <form onSubmit={submit} className="grid gap-3 p-5">
            <label htmlFor="reset-email" className="text-[11px] font-extrabold uppercase tracking-[0.1em] opacity-55">
              Email
            </label>
            <input
              id="reset-email"
              type="email"
              required
              autoFocus
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@example.com"
              className="w-full px-[12px] py-[10px] text-[14px]"
              style={fieldStyle}
            />

            {error && (
              <div
                role="alert"
                className="px-[12px] py-[10px] text-[13px]"
                style={{ background: 'var(--chip-bg)', border: 'var(--brd-w) solid var(--accent)', borderRadius: 'var(--r-sm)' }}
              >
                {error}
              </div>
            )}

            <div className="mt-1 flex flex-wrap items-center gap-3">
              <Button type="submit" variant="solid" disabled={busy || !email}>
                {busy ? <Spinner size={14} /> : null}
                Send reset link
              </Button>
              <Link href="/signin" className="text-[13px] font-extrabold opacity-70 hover:opacity-100">
                Back to sign in
              </Link>
            </div>
          </form>
        )}
      </Panel>
    </main>
  )
}
