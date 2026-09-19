'use client'

// One entry point for all three sign-in methods. GitHub and Google redirect to
// the provider; email/password posts straight to the backend. All three end at
// the same place — a JWT in useAuth — so nothing downstream cares which was used.
//
// Layout ported from the Citely-Modernist auth.html reference: a two-pane
// editorial shell on desktop (accent-filled brand panel + centered form),
// collapsing to the form alone below `lg`. The reference's own top-bar
// back-link and theme toggle are deliberately dropped — this app already has
// a persistent global Header with both, and duplicating a second theme
// toggle on one page would just be two controls fighting over one setting.

import { useCallback, useEffect, useState } from 'react'
import Link from 'next/link'
import { useRouter } from 'next/navigation'
import { Eye, EyeOff, Github, Mail } from 'lucide-react'

import { AUTH_CALLBACK_URL, GITHUB_CLIENT_ID, GOOGLE_CLIENT_ID, STORAGE_KEYS } from '@/config'
import { useAuth } from '@/hooks/useAuth'
import { useToast } from '@/hooks/useToast'
import { ApiError, signInEmail, signUpEmail } from '@/services/api'
import { BrandMark } from '@/components/BrandMark'
import { Button, Spinner } from '@/components/ui'

type Mode = 'signin' | 'signup'

const fieldStyle = {
  color: 'var(--ink)',
  background: 'var(--chip-bg)',
  border: 'var(--brd-w) solid var(--brd)',
  borderRadius: 'var(--r-sm)',
} as const

const COPY: Record<Mode, { eyebrow: string; title: string; subtitle: string }> = {
  signin: {
    eyebrow: 'WELCOME BACK.',
    title: 'Good to see you again.',
    subtitle: 'Sign in to pick up where you left off.',
  },
  signup: {
    eyebrow: 'YOUR SPACE TO THINK.',
    title: 'Make yourself at home.',
    subtitle: 'One place for your files, questions, and next big idea.',
  },
}

export function SignInView() {
  const router = useRouter()
  const { isAuthenticated, hydrated, signIn } = useAuth()
  const { flash } = useToast()

  const [mode, setMode] = useState<Mode>('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showPassword, setShowPassword] = useState(false)

  // Already signed in — don't make them do it again.
  useEffect(() => {
    if (hydrated && isAuthenticated) router.replace('/home')
  }, [hydrated, isAuthenticated, router])

  const startOauth = useCallback((provider: 'github' | 'google') => {
    const clientId = provider === 'github' ? GITHUB_CLIENT_ID : GOOGLE_CLIENT_ID
    if (!clientId) {
      setError(
        `${provider === 'github' ? 'GitHub' : 'Google'} sign-in isn't configured for this deployment.`,
      )
      return
    }

    // `state` does double duty: CSRF defence, and it tells the shared callback
    // page which provider to exchange the code with.
    const state = `${provider}:${crypto.randomUUID()}`
    try {
      sessionStorage.setItem(STORAGE_KEYS.oauthState, state)
    } catch {
      /* private browsing — the callback falls back to parsing the prefix */
    }

    const url =
      provider === 'github'
        ? `https://github.com/login/oauth/authorize?client_id=${encodeURIComponent(clientId)}` +
          `&redirect_uri=${encodeURIComponent(AUTH_CALLBACK_URL)}&scope=read:user%20user:email&state=${encodeURIComponent(state)}`
        : `https://accounts.google.com/o/oauth2/v2/auth?client_id=${encodeURIComponent(clientId)}` +
          `&redirect_uri=${encodeURIComponent(AUTH_CALLBACK_URL)}&response_type=code` +
          `&scope=${encodeURIComponent('openid email profile')}&state=${encodeURIComponent(state)}`

    window.location.assign(url)
  }, [])

  const submitEmail = useCallback(
    async (event: React.FormEvent) => {
      event.preventDefault()
      if (busy) return
      setError(null)
      setBusy(true)
      try {
        if (mode === 'signup') {
          await signUpEmail(email.trim(), password)
          // The account exists but is unverified until the emailed code is
          // entered, so there is no token yet — hand off to /verify-email.
          router.push(`/verify-email?email=${encodeURIComponent(email.trim())}`)
          return
        }
        const result = await signInEmail(email.trim(), password)
        signIn(result)
        flash('Signed in.')
        router.replace('/home')
      } catch (err) {
        const apiErr = err instanceof ApiError ? err : null
        // An unverified account can't log in — send them to finish, rather
        // than leaving them re-typing a password that was never the problem.
        if (apiErr?.detail?.toLowerCase().includes('not verified')) {
          router.push(`/verify-email?email=${encodeURIComponent(email.trim())}`)
          return
        }
        setError(apiErr?.detail ?? (err instanceof Error ? err.message : 'Sign-in failed'))
      } finally {
        setBusy(false)
      }
    },
    [busy, email, flash, mode, password, router, signIn],
  )

  const copy = COPY[mode]

  return (
    <div className="grid min-h-[calc(100dvh-56px)] lg:grid-cols-[46%_54%]">
      {/* Editorial panel — hidden below lg, matching the reference's own
          breakpoint decision to drop it rather than squeeze it. */}
      <aside
        className="relative isolate hidden overflow-hidden lg:flex lg:flex-col lg:justify-between"
        style={{ background: 'var(--accent)', color: 'var(--on-accent)', padding: '40px 55px' }}
      >
        <Link href="/" className="relative z-10 flex items-center gap-[10px] text-[15px] font-extrabold">
          <BrandMark size={24} />
          CITELY
        </Link>

        <div className="relative z-10" style={{ padding: '60px 0 40px' }}>
          <span className="mb-[26px] block text-[10px] font-extrabold uppercase tracking-[0.15em] opacity-80">
            {copy.eyebrow}
          </span>
          <h1 className="font-bold" style={{ fontSize: 'clamp(38px, 3.6vw, 58px)', lineHeight: 1.06, letterSpacing: '-0.03em' }}>
            Your next<br />good question<br />starts{' '}
            <em style={{ fontFamily: 'Georgia, serif', fontWeight: 400, fontStyle: 'italic' }}>here.</em>
          </h1>

          <div className="relative mt-9 max-w-[360px]" style={{ borderTop: '1px solid rgba(255,255,255,0.4)', borderBottom: '1px solid rgba(255,255,255,0.4)', padding: '18px 0' }}>
            <div className="auth-evidence-lines absolute -top-[3px] left-0 flex h-1 w-full gap-1 overflow-hidden" aria-hidden>
              <i /><i /><i /><i />
            </div>
            <span className="flex justify-between text-[10px] tracking-[0.12em]">01 / SOURCE</span>
            <p className="my-5" style={{ fontFamily: 'Georgia, serif', fontSize: 19, lineHeight: 1.5 }}>
              &ldquo;Good decisions begin with something you can{' '}
              <mark className="auth-quote-mark">point to.</mark>&rdquo;
            </p>
            <span className="flex justify-between text-[10px] tracking-[0.12em]">02 / UNDERSTANDING &#8599;</span>
          </div>
        </div>

        <div className="relative z-10 flex flex-wrap items-center justify-between gap-3 text-[10px] tracking-[0.05em]">
          <span>GROUNDED ANSWERS, CITED.</span>
        </div>

        <div className="auth-running-type" aria-hidden style={{ color: 'color-mix(in srgb, var(--on-accent) 8%, transparent)' }}>
          source. answer. clarity.
        </div>
      </aside>

      {/* Form column */}
      <section className="flex flex-col px-6 py-10 lg:px-[45px]">
        <div className="mx-auto w-full max-w-[420px] py-8">
          <div className="mb-7 flex gap-6" style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }} role="tablist" aria-label="Account access">
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'signup'}
              onClick={() => { setMode('signup'); setError(null) }}
              className="pb-2 text-[14px] font-semibold"
              style={{
                borderBottom: mode === 'signup' ? '2px solid var(--accent)' : '2px solid transparent',
                opacity: mode === 'signup' ? 1 : 0.55,
              }}
            >
              Sign up
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === 'signin'}
              onClick={() => { setMode('signin'); setError(null) }}
              className="pb-2 text-[14px] font-semibold"
              style={{
                borderBottom: mode === 'signin' ? '2px solid var(--accent)' : '2px solid transparent',
                opacity: mode === 'signin' ? 1 : 0.55,
              }}
            >
              Log in
            </button>
          </div>

          <span className="mb-3 block text-[10px] font-extrabold uppercase tracking-[0.12em]" style={{ color: 'var(--accent)' }}>
            {copy.eyebrow}
          </span>
          <h2 className="font-semibold" style={{ fontSize: 32, lineHeight: 1.12, letterSpacing: '-0.02em', color: 'var(--ink)' }}>
            {copy.title}
          </h2>
          <p className="mb-6 mt-3 text-[14px] leading-[1.65] opacity-70">{copy.subtitle}</p>

          <div className="grid gap-[10px]">
            <Button variant="ghost" onClick={() => startOauth('github')} disabled={busy}>
              <Github size={15} aria-hidden />
              Continue with GitHub
            </Button>
            <Button variant="ghost" onClick={() => startOauth('google')} disabled={busy}>
              <Mail size={15} aria-hidden />
              Continue with Google
            </Button>
          </div>

          <div className="my-6 flex items-center gap-4">
            <span className="h-px flex-1" style={{ background: 'var(--brd)' }} />
            <span className="text-[11px] opacity-55">or continue with email</span>
            <span className="h-px flex-1" style={{ background: 'var(--brd)' }} />
          </div>

          <form onSubmit={submitEmail} className="grid gap-4">
            <div>
              <label htmlFor="email" className="mb-[7px] block text-[13px] font-medium">
                Email address
              </label>
              <input
                id="email"
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="w-full px-[13px] py-[12px] text-[14px]"
                style={fieldStyle}
              />
            </div>

            <div>
              <div className="mb-[7px] flex items-center justify-between gap-4">
                <label htmlFor="password" className="text-[13px] font-medium">
                  Password
                </label>
                {mode === 'signin' && (
                  <Link href="/forgot-password" className="text-[12px] font-medium" style={{ color: 'var(--accent)' }}>
                    Forgot password?
                  </Link>
                )}
              </div>
              <div className="relative">
                <input
                  id="password"
                  type={showPassword ? 'text' : 'password'}
                  required
                  minLength={8}
                  autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={mode === 'signup' ? 'At least 8 characters' : '••••••••'}
                  className="w-full px-[13px] py-[12px] pr-11 text-[14px]"
                  style={fieldStyle}
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  aria-pressed={showPassword}
                  className="absolute right-0 top-0 flex h-full w-11 cursor-pointer items-center justify-center border-0 bg-transparent opacity-60 hover:opacity-100"
                >
                  {showPassword ? <EyeOff size={16} aria-hidden /> : <Eye size={16} aria-hidden />}
                </button>
              </div>
            </div>

            {error && (
              <div
                role="alert"
                className="px-[12px] py-[10px] text-[13px]"
                style={{ background: 'var(--chip-bg)', border: 'var(--brd-w) solid var(--accent)', borderRadius: 'var(--r-sm)' }}
              >
                {error}
              </div>
            )}

            <Button type="submit" variant="solid" disabled={busy || !email || !password}>
              {busy ? <Spinner size={14} /> : null}
              {mode === 'signin' ? 'Log in' : 'Create account'}
            </Button>
          </form>

          <button
            type="button"
            onClick={() => {
              setMode(mode === 'signin' ? 'signup' : 'signin')
              setError(null)
            }}
            className="mt-5 text-left text-[13px] underline opacity-70 hover:opacity-100"
          >
            {mode === 'signin' ? "No account? Create one" : 'Already have an account? Log in'}
          </button>
        </div>
      </section>
    </div>
  )
}
