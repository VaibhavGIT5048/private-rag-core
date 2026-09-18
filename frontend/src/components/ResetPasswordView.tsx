'use client'

// Completes a password reset from the link in the reset email. Reads
// `email`/`token` from the URL; on success there is deliberately no
// auto-sign-in (OWASP guidance) — the user logs in fresh with the new
// password on /signin.

import { useCallback, useState } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import { Eye, EyeOff } from 'lucide-react'

import { formatApiError } from '@/lib/apiError'
import { resetPassword } from '@/services/api'
import { Button, Panel, PanelHeader, Spinner } from '@/components/ui'

const fieldStyle = {
  color: 'var(--ink)',
  background: 'var(--chip-bg)',
  border: 'var(--brd-w) solid var(--brd)',
  borderRadius: 'var(--r-sm)',
} as const

export function ResetPasswordView() {
  const router = useRouter()
  const params = useSearchParams()
  const email = params.get('email') ?? ''
  const token = params.get('token') ?? ''

  const [newPassword, setNewPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const submit = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault()
      if (busy) return
      if (newPassword !== confirmPassword) {
        setError('Passwords do not match.')
        return
      }
      setError(null)
      setBusy(true)
      try {
        await resetPassword(email, token, newPassword)
        router.replace('/signin')
      } catch (err) {
        setError(formatApiError(err, 'That reset link is invalid or has expired.'))
      } finally {
        setBusy(false)
      }
    },
    [busy, confirmPassword, email, newPassword, router, token],
  )

  if (!email || !token) {
    return (
      <main className="mx-auto w-full max-w-[420px] px-6 py-16">
        <span className="mb-3 block text-[10px] font-extrabold uppercase tracking-[0.12em]" style={{ color: 'var(--accent)' }}>
          RESET PASSWORD.
        </span>
        <h1 className="font-semibold" style={{ fontSize: 32, lineHeight: 1.12, letterSpacing: '-0.02em', color: 'var(--ink)' }}>
          This link is invalid.
        </h1>
        <p className="mt-3 text-[14px] leading-[1.65] opacity-70">
          This reset link is missing information, already used, or expired. Request a new one below.
        </p>
        <div className="mt-6">
          <Button variant="solid" onClick={() => router.push('/forgot-password')}>
            Request a new link
          </Button>
        </div>
      </main>
    )
  }

  return (
    <main className="mx-auto w-full max-w-[420px] px-6 py-16">
      <span className="mb-3 block text-[10px] font-extrabold uppercase tracking-[0.12em]" style={{ color: 'var(--accent)' }}>
        RESET PASSWORD.
      </span>
      <h1 className="font-semibold" style={{ fontSize: 32, lineHeight: 1.12, letterSpacing: '-0.02em', color: 'var(--ink)' }}>
        Choose a new password.
      </h1>
      <p className="mt-3 text-[14px] leading-[1.65] opacity-70">
        Setting a new password for <strong>{email}</strong>.
      </p>

      <Panel className="mt-6">
        <PanelHeader title="New password" />
        <form onSubmit={submit} className="grid gap-3 p-5">
          <label htmlFor="new-password" className="text-[11px] font-extrabold uppercase tracking-[0.1em] opacity-55">
            New password
          </label>
          <div className="relative">
            <input
              id="new-password"
              type={showPassword ? 'text' : 'password'}
              required
              minLength={8}
              autoFocus
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="At least 8 characters"
              className="w-full px-[12px] py-[10px] pr-10 text-[14px]"
              style={fieldStyle}
            />
            <button
              type="button"
              onClick={() => setShowPassword((v) => !v)}
              aria-label={showPassword ? 'Hide password' : 'Show password'}
              aria-pressed={showPassword}
              className="absolute right-0 top-0 flex h-full w-10 cursor-pointer items-center justify-center border-0 bg-transparent opacity-60 hover:opacity-100"
            >
              {showPassword ? <EyeOff size={16} aria-hidden /> : <Eye size={16} aria-hidden />}
            </button>
          </div>

          <label htmlFor="confirm-password" className="mt-1 text-[11px] font-extrabold uppercase tracking-[0.1em] opacity-55">
            Confirm password
          </label>
          <input
            id="confirm-password"
            type={showPassword ? 'text' : 'password'}
            required
            minLength={8}
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            placeholder="Re-enter your new password"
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
            <Button type="submit" variant="solid" disabled={busy || !newPassword || !confirmPassword}>
              {busy ? <Spinner size={14} /> : null}
              Reset password
            </Button>
          </div>
        </form>
      </Panel>
    </main>
  )
}
