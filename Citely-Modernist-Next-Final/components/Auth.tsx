"use client";
import { useCallback, useEffect, useState, useRef, type FormEvent } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import Editorial from "./Editorial";
import { adapter, landingFor, needsCode, type CodeChallenge, type Session } from "@/lib/adapter";
import { ApiError, getMe, SIGNIN_NOTICE_KEY, listMyInvitations, acceptInvitation, type InvitationForMe } from "@/services/api";
import { invitationOutcome, expiresText } from "@/lib/org-people.mjs";
import { OPEN_SIGNUP, asset } from "@/config";
import { ensureReachable, markServerUnknown, ReachCancelledError } from "@/lib/reach";
import CitelyLoader from "./CitelyLoader";
import { ThemeButton, useSession } from "./Shell";
import { Turnstile, TURNSTILE_SITE_KEY } from "./Turnstile";
import { passwordChecks, passwordStrength } from "@/lib/password-rules.mjs";
import { takeLinkToken, takeResetLink } from "@/lib/link-token.mjs";

const RETRY_AFTER_RESTART =
  "The server didn’t answer in time. It is answering now — please try again.";
const isTransient = (e: unknown) => e instanceof ApiError && e.isTransient;
const isCancelled = (e: unknown) =>
  e instanceof ReachCancelledError || (e instanceof ApiError && e.isCancelled);

/** Checks quietly that the server answers when the page opens, so a submit
 *  rarely waits. `wait()` resolves once it answers (retrying through a
 *  restart) and rejects with a plain message when it is down. */
function useServer() {
  const ctrl = useRef<AbortController | null>(null);
  useEffect(() => {
    const c = new AbortController();
    ctrl.current = c;
    ensureReachable({ signal: c.signal }).catch(() => { /* wait() reports it when it matters */ });
    return () => c.abort();
  }, []);
  return useCallback(() => ensureReachable({ signal: ctrl.current?.signal }), []);
}
export function PasswordField({
  label = "Password",
  value,
  onChange,
  id = "password",
  confirm = false,
}: {
  label?: string;
  value: string;
  onChange: (v: string) => void;
  id?: string;
  confirm?: boolean;
}) {
  const [show, setShow] = useState(false);
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="password-input">
        <input
          id={id}
          type={show ? "text" : "password"}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          required
          minLength={confirm ? 12 : 1}
          maxLength={128}
          autoComplete={confirm ? "new-password" : "current-password"}
        />
        <button
          type="button"
          aria-label={(show ? "Hide " : "Show ") + label.toLowerCase()}
          aria-pressed={show}
          onClick={() => { buddyAsk(show ? "privacy" : "peek"); setShow(!show); }}
        >
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.6"
            aria-hidden="true"
          >
            <path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z" />
            <circle cx="12" cy="12" r="3" />
            {show && <path d="m3 3 18 18" />}
          </svg>
        </button>
      </div>
    </div>
  );
}
// The buddy in the sign-in panel is told what happened; it never reads or touches the form.
const buddyAsk = (mode: string, say?: string) => { if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent("citely-buddy", { detail: { mode, say } })); };

/** Live checklist under a new password. The server applies the same rules
 *  (and also rejects the most common passwords). */
export function PasswordChecklist({ password, email = "" }: { password: string; email?: string }) {
  if (!password) return null;
  const checks = passwordChecks(password, email), strength = passwordStrength(password, email);
  return (
    <div className="password-checklist" aria-live="polite">
      <div className={`password-meter ${strength}`}><span /><b>{strength === "strong" ? "Strong" : strength === "fair" ? "Good" : "Too weak"}</b></div>
      <ul>
        {checks.map((c) => (
          <li key={c.id} className={c.ok ? "ok" : ""}>{c.ok ? "✓" : "•"} {c.label}</li>
        ))}
      </ul>
    </div>
  );
}

export function EmailField({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}) {
  return (
    <div className="field">
      <label htmlFor="email">Email address</label>
      <input
        id="email"
        type="email"
        required
        autoComplete="email"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="you@company.com"
        maxLength={254}
      />
    </div>
  );
}
function ErrorMessage({ error }: { error: string }) {
  return error ? (
    <div className="auth-result" role="alert">
      {error}
    </div>
  ) : null;
}
/** A page restored by Back (the back-forward cache) comes back exactly as it was left, including a sign-in that was
 *  under way when the browser went to Google or GitHub: nothing will ever finish it, so the form is freed again. */
function useFreedOnRestore(free: () => void) {
  useEffect(() => {
    const restored = (e: PageTransitionEvent) => { if (e.persisted) free(); };
    window.addEventListener("pageshow", restored);
    return () => window.removeEventListener("pageshow", restored);
  }, [free]);
}
/** "Check your inbox": the code emailed to an approved account at sign-in.
 *  Trusting the browser skips this step there for 30 days. */
export function CodeStep({ challenge, onDone, onCancel }: {
  challenge: CodeChallenge; onDone: (session: Session) => void; onCancel: () => void;
}) {
  const [ticket, setTicket] = useState(challenge.ticket),
    [sentTo, setSentTo] = useState(challenge.sentTo),
    [code, setCode] = useState(""),
    [trust, setTrust] = useState(false),       // never trusted unless asked: it may be a shared computer
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [cooldown, setCooldown] = useState(60);
  const inFlight = useRef(false);
  useFreedOnRestore(useCallback(() => { inFlight.current = false; setBusy(false); }, []));
  useEffect(() => {
    if (cooldown <= 0) return;
    const t = setTimeout(() => setCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => clearTimeout(t);
  }, [cooldown]);
  const run = async (action: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try { await action(); }
    catch (err) { setError((err as Error).message); }
    finally { inFlight.current = false; setBusy(false); }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    return run(async () => onDone(await adapter.enterCode(ticket, code, trust)));
  };
  const resend = () => run(async () => {
    const next = await adapter.resendLoginCode(ticket);
    setTicket(next.ticket);
    setSentTo(next.sent_to);
    setCode("");
    setCooldown(60);
  });
  return (
    <div className="code-step">
      <span className="tiny-label form-eyebrow">CONFIRM IT&rsquo;S YOU.</span>
      <h2>Enter your code.</h2>
      <p className="auth-subtitle">Enter the 6-digit code we sent to <strong>{sentTo}</strong>.</p>
      <form onSubmit={submit}>
        <fieldset disabled={busy}>
          <div className="field">
            <label htmlFor="login-code">Sign-in code</label>
            <input id="login-code" className="otp-input" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} required autoFocus
              value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} />
          </div>
          <label className="trust-check">
            <input type="checkbox" checked={trust} onChange={(e) => setTrust(e.target.checked)} />
            <span>Trust this browser for 30 days</span>
          </label>
          <p className="notice">Don&rsquo;t tick this on a shared or public computer. No email yet? Check your spam folder.</p>
          <button type="submit" className="btn primary submit-button" disabled={code.length !== 6}>
            {busy ? "Please wait…" : "Verify"} <span>↗</span>
          </button>
        </fieldset>
      </form>
      <ErrorMessage error={error} />
      <button className="switch-mode" disabled={busy || cooldown > 0} onClick={resend} aria-live="polite">
        {cooldown ? "Send a new code in " + cooldown + "s" : "Send a new code"}
      </button>
      <button className="switch-mode" disabled={busy} onClick={onCancel}>Use another account</button>
    </div>
  );
}

/** What the emailed sign-up link opens: choose a password for the address the link was sent to. The token is read from
 *  the address fragment and removed from the address at once. Looking at the page uses nothing and signs nobody in;
 *  choosing a password uses the link and creates the account, and nobody is signed in by that either: the person goes
 *  on to the normal sign-in (password, then the code emailed to them). */
/** The sign-in page's frame (the coral panel with the buddy, the back link, the foot) around the account pages: complete sign-up, forgot and reset password, review. */
function AuthFrame({ children }: { children: React.ReactNode }) {
  return (
    <div className="auth-page">
      <div className="auth-shell">
        <Editorial />
        <section className="auth-main">
          <div className="auth-top">
            <Link href="/" className="back-link">← Back to Citely</Link>
            <ThemeButton />
          </div>
          <div className="auth-form-wrap framed">{children}</div>
          <footer className="auth-foot">
            <span>Citely · Grounded answers, cited.</span>
            <Link href="/#faq">Have a question? ↗</Link>
          </footer>
        </section>
      </div>
    </div>
  );
}

export function SignupLinkPage() {
  return <AuthFrame><SignupLinkBody /></AuthFrame>;
}
function SignupLinkBody() {
  const [view, setView] = useState<"loading" | "invalid" | "ready" | "done">("loading"),
    [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [confirm, setConfirm] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  const token = useRef<string | null>(null);
  const inFlight = useRef(false);
  const waitForServer = useServer();
  useEffect(() => {
    if (token.current !== null) return;            // the fragment can be taken once
    token.current = takeLinkToken(window);
    if (!token.current) { setView("invalid"); return; }
    const look = () => adapter.inspectLink(token.current as string);
    look()
      .catch(async (err) => {
        if (!isTransient(err)) throw err;          // looking changes nothing, so one retry once the server answers is safe
        markServerUnknown();
        await ensureReachable();
        return look();
      })
      .then((info) => {
        if (info.purpose !== "signup") { setView("invalid"); return; }
        setEmail(info.email);
        setView("ready");
      })
      .catch((err) => {
        if (err instanceof ApiError && err.status === 400) setView("invalid");
        else if (!isCancelled(err)) { setError((err as Error).message); setView("invalid"); }
      });
  }, []);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (inFlight.current) return;
    if (password !== confirm) { setError("Passwords do not match."); return; }
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      await waitForServer();
      try {
        await adapter.completeSignup(token.current as string, password);
        setView("done");
        return;
      } catch (err) {
        // Never repeated automatically: the link is used once. Wait for the server, then let the person decide.
        if (!isTransient(err)) throw err;
        markServerUnknown();
        await waitForServer();
        throw Error(RETRY_AFTER_RESTART);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 400 && /link/i.test(err.message)) setView("invalid");
      else if (!isCancelled(err)) setError((err as Error).message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };
  if (view === "loading") return <div className="status-page">Loading…</div>;
  if (view === "invalid")
    return (
      <section className="account-simple">
        <h1>This link is invalid or has expired.</h1>
        <p className="auth-subtitle">{error || "Links work once, for a short time. Ask for a new one."}</p>
        <Link className="btn primary" href="/signin?mode=signup">Ask for a new link</Link>
      </section>
    );
  if (view === "done")
    return (
      <section className="account-simple">
        <span className="tiny-label form-eyebrow">YOU&rsquo;RE SET.</span>
        <h1>Account created.</h1>
        <p className="auth-subtitle">Sign in with <strong>{email}</strong> and the password you just chose.</p>
        <Link className="btn primary" href="/signin">Sign in</Link>
      </section>
    );
  return (
    <section className="account-simple">
      <span className="tiny-label form-eyebrow">ALMOST THERE.</span>
      <h1>Choose your password.</h1>
      <p className="auth-subtitle">For <strong>{email}</strong>. You will sign in with it next.</p>
      <form onSubmit={submit}>
        <fieldset disabled={busy}>
          <PasswordField label="New password" value={password} onChange={setPassword} confirm />
          <PasswordChecklist password={password} email={email} />
          <PasswordField id="confirm-password" label="Confirm password" value={confirm} onChange={setConfirm} confirm />
          <button type="submit" className="btn primary submit-button" disabled={passwordStrength(password, email) === "weak"}>
            {busy ? "Please wait…" : "Create account"} <span>↗</span>
          </button>
        </fieldset>
      </form>
      <ErrorMessage error={error} />
      <Link className="switch-mode" href="/signin">Back to sign in</Link>
    </section>
  );
}

// A quick, on-the-page hint for the most common personal mailboxes; the
// server decides with the full list (APP/auth/lists/personal_domains.txt).
const PERSONAL_DOMAINS = new Set(["gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "msn.com", "yahoo.com",
  "yahoo.co.in", "yahoo.co.uk", "ymail.com", "rocketmail.com", "icloud.com", "me.com", "mac.com", "aol.com", "proton.me", "protonmail.com",
  "pm.me", "rediffmail.com", "zoho.com", "zohomail.in", "gmx.com", "mail.com", "yandex.com", "tutanota.com"]);
const looksPersonal = (email: string) => PERSONAL_DOMAINS.has(email.trim().toLowerCase().split("@")[1] || "");

export function SignIn() {
  const query = useSearchParams(),
    router = useRouter();
  const { setSession } = useSession();
  // "signup" is for people whose access was approved (the approval email
  // links here); everyone else requests access from the demo page.
  const [mode, setMode] = useState<"signin" | "signup">(query.get("mode") === "signup" ? "signup" : "signin"),
    [email, setEmail] = useState(query.get("email") || ""),
    [password, setPassword] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [captcha, setCaptcha] = useState(""),
    [captchaReset, setCaptchaReset] = useState(0),
    [challenge, setChallenge] = useState<CodeChallenge | null>(null),
    [linkAskedFor, setLinkAskedFor] = useState("");       // the address a sign-up link was asked for
  const signup = mode === "signup";
  const [suspended, setSuspended] = useState(query.get("reason") === "suspended");
  // Signed out by a suspension while in the workspace: the note says why.
  useEffect(() => {
    try {
      if (sessionStorage.getItem(SIGNIN_NOTICE_KEY) === "suspended") setSuspended(true);
      sessionStorage.removeItem(SIGNIN_NOTICE_KEY);
    } catch { /* private browsing */ }
  }, []);
  const arrive = (session: Session) => { buddyAsk("cheer", "Welcome back!"); setSession(session); router.push(landingFor(session)); };
  useEffect(() => { if (error) buddyAsk("sad", "That didn’t work."); }, [error]);
  const waitForServer = useServer();
  // `busy` disables the form only after React re-renders; a second Enter
  // press can land before that. The ref blocks it synchronously.
  const inFlight = useRef(false);
  useFreedOnRestore(useCallback(() => { inFlight.current = false; setBusy(false); }, []));
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      await waitForServer();
      if (signup) {
        if (TURNSTILE_SITE_KEY && !captcha) throw Error("Please complete the human check.");
        try {
          await adapter.signUp(email, captcha);
        } catch (err) {
          // Never repeated automatically: a second attempt could send another
          // verification email. Wait for the server, then let the user decide.
          if (!isTransient(err)) throw err;
          markServerUnknown();
          await waitForServer();
          throw Error(RETRY_AFTER_RESTART);
        } finally {
          // A human-check token works once; get a fresh one for any retry.
          setCaptcha("");
          setCaptchaReset((n) => n + 1);
        }
        setLinkAskedFor(email.trim());
        return;
      }
      let result;
      try {
        result = await adapter.signIn(email, password);
      } catch (err) {
        // Logging in again has no side effect beyond (at most) a fresh code,
        // so one retry after the server is confirmed ready is safe.
        if (!isTransient(err)) throw err;
        markServerUnknown();
        await waitForServer();
        result = await adapter.signIn(email, password);
      }
      if (needsCode(result)) setChallenge(result);
      else arrive(result);
    } catch (err) {
      if (!isCancelled(err)) setError((err as Error).message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };
  const switchMode = (next: "signin" | "signup") => {
    setMode(next);
    setError("");
    router.replace(next === "signup" ? "/signin/?mode=signup" : "/signin/");
  };
  const oauth = async (provider: "google" | "github") => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      // The provider hands back a single-use code. It must be exchanged
      // against a server that is already up: a timeout there cannot be retried.
      await waitForServer();
      buddyAsk("privacy", "Eyes closed while you sign in.");
      const url = await adapter.oauthStart(provider);
      const target = new URL(url, window.location.origin);
      if (!["http:", "https:"].includes(target.protocol))
        throw Error("Invalid authentication redirect.");
      window.location.assign(target.href);
    } catch (err) {
      if (!isCancelled(err)) setError((err as Error).message);
      inFlight.current = false;
      setBusy(false);
    }
  };
  return (
    <div className="auth-page">
      <div className="auth-shell">
        <Editorial />
        <section className="auth-main">
          <div className="auth-top">
            <Link href="/" className="back-link">← Back to Citely</Link>
            <ThemeButton />
          </div>
          <div className="auth-form-wrap">
            {challenge ? (
              <CodeStep challenge={challenge} onDone={arrive} onCancel={() => { setChallenge(null); setPassword(""); }} />
            ) : linkAskedFor ? (
              <div className="code-step inbox-step">
                <span className="mailglyph" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"><path d="M3 6h18v12H3zM3 7l9 6 9-6" /></svg></span>
                <span className="tiny-label form-eyebrow">ONE MORE STEP.</span>
                <h2>Check your inbox.</h2>
                <p className="auth-subtitle">
                  If <strong>{linkAskedFor}</strong> can sign up, we sent a link to finish creating your account. Open it on any
                  device and choose your password. It expires in 30 minutes.
                </p>
                <p className="notice callout">No email yet? Check your spam folder. Earlier links keep working until they expire.</p>
                <button className="switch-mode" onClick={() => setLinkAskedFor("")}>Use a different address</button>
              </div>
            ) : (<>
            <div className="mode" data-mode={mode} role="group" aria-label="Sign in or create an account">
              <span className="knob" />
              <button type="button" aria-pressed={!signup} disabled={busy} onClick={() => switchMode("signin")}>Sign in</button>
              <button type="button" aria-pressed={signup} disabled={busy} onClick={() => switchMode("signup")}>Create account</button>
            </div>
            <span className="tiny-label form-eyebrow">
              {signup ? "NEW TO CITELY." : "EXISTING MEMBERS."}
            </span>
            <h2>
              {signup ? "Create your account." : "Back to better thinking."}
            </h2>
            <p className="auth-subtitle">
              {signup
                ? OPEN_SIGNUP
                  ? "Create your account and start right away."
                  : "Create your account. We review new accounts and email you as soon as you’re in."
                : "Sign in to your Citely account."}
            </p>
            {signup && (
              <p className="auth-policy">
                <strong>Personal email</strong> (Gmail, Outlook, iCloud…)? Continue with Google or GitHub.{" "}
                <strong>Work email?</strong> Enter it below and we will email you a link to finish creating your account.
              </p>
            )}
            {suspended && !signup && (
              <p className="auth-result" role="alert">
                This account is suspended. If you think this is a mistake, contact hello@citelyapp.tech.
              </p>
            )}
            <div className="provider-buttons">
              <button
                className="provider"
                disabled={busy}
                onClick={() => oauth("github")}
              >
                <svg aria-hidden="true" fill="currentColor" viewBox="0 0 24 24">
                  <path d="M12 .8a11.2 11.2 0 0 0-3.54 21.83c.56.1.77-.24.77-.54v-2.1c-3.13.68-3.8-1.33-3.8-1.33-.51-1.3-1.25-1.65-1.25-1.65-1.02-.7.08-.69.08-.69 1.13.08 1.72 1.16 1.72 1.16 1 1.72 2.62 1.22 3.26.94.1-.73.39-1.22.71-1.5-2.5-.29-5.13-1.25-5.13-5.56 0-1.23.44-2.23 1.16-3.01-.12-.28-.5-1.43.11-2.98 0 0 .95-.3 3.08 1.15a10.65 10.65 0 0 1 5.6 0c2.14-1.45 3.08-1.15 3.08-1.15.61 1.55.23 2.7.12 2.98.72.78 1.16 1.78 1.16 3.01 0 4.32-2.63 5.27-5.14 5.55.4.35.76 1.03.76 2.08v3.1c0 .3.2.65.78.54A11.2 11.2 0 0 0 12 .8Z"></path>
                </svg>
                Continue with GitHub
              </button>
              <button
                className="provider"
                disabled={busy}
                onClick={() => oauth("google")}
              >
                <svg aria-hidden="true" viewBox="0 0 24 24">
                  <path
                    d="M21.6 12.23c0-.71-.06-1.39-.18-2.05H12v3.88h5.38a4.6 4.6 0 0 1-2 3.02v2.51h3.24c1.89-1.74 2.98-4.3 2.98-7.36Z"
                    fill={"var(--provider-4285F4)"}
                  ></path>
                  <path
                    d="M12 22c2.7 0 4.96-.89 6.62-2.41l-3.24-2.51c-.89.6-2.03.96-3.38.96-2.6 0-4.81-1.76-5.6-4.12H3.05v2.59A10 10 0 0 0 12 22Z"
                    fill={"var(--provider-34A853)"}
                  ></path>
                  <path
                    d="M6.4 13.92a6 6 0 0 1 0-3.84V7.49H3.05a10 10 0 0 0 0 9.02l3.35-2.59Z"
                    fill={"var(--provider-FBBC05)"}
                  ></path>
                  <path
                    d="M12 5.96c1.47 0 2.79.51 3.82 1.51l2.87-2.87A9.6 9.6 0 0 0 12 2a10 10 0 0 0-8.95 5.49l3.35 2.59C7.19 7.72 9.4 5.96 12 5.96Z"
                    fill={"var(--provider-EA4335)"}
                  ></path>
                </svg>
                Continue with Google
              </button>
            </div>
            <div className="auth-divider">
              <span>{signup ? "or sign up with a work email" : "or continue with email"}</span>
            </div>
            <form onSubmit={submit}>
              <fieldset disabled={busy}>
                <EmailField value={email} onChange={setEmail} />
                {signup && looksPersonal(email) && (
                  <p className="auth-hint" role="status">
                    That&rsquo;s a personal address: please use <strong>Continue with Google</strong> or <strong>GitHub</strong> above.
                    Email and password sign-up is for work addresses.
                  </p>
                )}
                {signup ? (
                  <Turnstile onToken={setCaptcha} resetKey={captchaReset} onError={setError} />
                ) : (
                  <>
                    <PasswordField value={password} onChange={setPassword} />
                    <Link className="forgot" href="/forgot-password">
                      Forgot password?
                    </Link>
                  </>
                )}
                <button
                  className="btn primary submit-button"
                  type="submit"
                  disabled={signup && (looksPersonal(email) || (!!TURNSTILE_SITE_KEY && !captcha))}
                >
                  {busy
                    ? "Please wait…"
                    : signup
                      ? "Send me a link"
                      : "Log in"}
                  <span>↗</span>
                </button>
              </fieldset>
            </form>
            <ErrorMessage error={error} />
            {signup ? (
              <button className="switch-mode" disabled={busy} onClick={() => switchMode("signin")}>
                Already have an account? Log in
              </button>
            ) : (
              <>
                <button className="switch-mode" disabled={busy} onClick={() => switchMode("signup")}>
                  New here? Create an account
                </button>
                {!OPEN_SIGNUP && <Link className="switch-mode" href="/try-demo/">Prefer a guided look? Request demo access ↗</Link>}
              </>
            )}
            </>)}
          </div>
          <footer className="auth-foot">
            <span>Citely · Grounded answers, cited.</span>
            <Link href="/#faq">Have a question? ↗</Link>
          </footer>
        </section>
      </div>
    </div>
  );
}
export function AccountPage(props: { kind: "forgot" | "reset" | "callback" }) {
  // the OAuth callback shows its own progress; the others sit in the sign-in frame
  return props.kind === "callback" ? <AccountBody {...props} /> : <AuthFrame><AccountBody {...props} /></AuthFrame>;
}
function AccountBody({
  kind,
}: {
  kind: "forgot" | "reset" | "callback";
}) {
  const query = useSearchParams(),
    router = useRouter(),
    { setSession } = useSession();
  const [email, setEmail] = useState(""),
    [password, setPassword] = useState(""),
    [confirm, setConfirm] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [sent, setSent] = useState(false),
    [sentNote, setSentNote] = useState("");
  // A reset link's address and token come from the address fragment, once, and leave the address bar at once.
  // undefined: not read yet; null: no usable link.
  const [resetLink, setResetLink] = useState<{ email: string; token: string } | null | undefined>(undefined);
  useEffect(() => {
    if (kind !== "reset") return;
    const found = takeResetLink(window);
    setResetLink(found);
    if (found) setEmail(found.email);
  }, [kind]);
  const token = resetLink?.token ?? null;
  const started = useRef(false);
  const waitForServer = useServer();
  const inFlight = useRef(false);
  const [challenge, setChallenge] = useState<CodeChallenge | null>(null);
  const arrive = (s: Session) => { setSession(s); router.replace(landingFor(s)); };
  useEffect(() => {
    if (kind !== "callback" || started.current) return;
    started.current = true;
    // Deliberately not cancelled on cleanup: the provider's code is single-use,
    // so this exchange must run to completion exactly once. Waiting for the
    // server first means it is never spent against one that is restarting.
    const params = new URLSearchParams(query.toString());
    ensureReachable()
      .then(() => adapter.oauthCallback(params))
      .then((result) => {
        if (needsCode(result)) { setChallenge(result); return; }
        setSession(result);
        router.replace(landingFor(result));
      })
      .catch((e) => setError(e.message));
  }, [kind, query, router, setSession]);
  /** Runs an action that must not be repeated automatically (it sends an
   *  email, consumes a code or a reset token). On a transient failure it waits
   *  until the server is ready and asks the user to resubmit. */
  const once = async (action: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      await waitForServer();
      try {
        await action();
      } catch (err) {
        if (!isTransient(err)) throw err;
        markServerUnknown();
        await waitForServer();
        throw Error(RETRY_AFTER_RESTART);
      }
    } catch (err) {
      if (!isCancelled(err)) setError((err as Error).message);
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (kind === "reset" && password !== confirm) {
      setError("Passwords do not match.");
      return;
    }
    return once(async () => {
      if (kind === "forgot") {
        const answer = await adapter.forgotPassword(email);
        // Work accounts are reset by the admin; the server says so.
        setSentNote(answer?.admin_reset ? answer.detail : "");
        setSent(true);
      }
      if (kind === "reset") {
        await adapter.resetPassword(email, token!, password);
        // The link is spent: say so here, with the way back to sign in, rather than leaving without a word.
        setSentNote("Your password is changed. Sign in with your new password.");
        setSent(true);
      }
    });
  };
  if (kind === "callback" && challenge)
    return (
      <section className="account-simple">
        <CodeStep challenge={challenge} onDone={arrive} onCancel={() => router.replace("/signin")} />
      </section>
    );
  if (kind === "callback")
    return (
      // Signing in continues into /home and the workspace: the same loader
      // carries on there (lib/citely-loader-motion.ts hands its place over).
      <CitelyLoader kind="signin" error={error ? `Could not sign you in. ${error}` : undefined}
        onRetry={() => router.replace("/signin")} retryLabel="Back to sign in" />
    );
  if (kind === "reset" && resetLink === undefined) return <div className="status-page">Loading…</div>;
  if (kind === "reset" && !resetLink)
    return (
      <section className="account-simple">
        <h1>This link is invalid.</h1>
        <Link className="btn primary" href="/forgot-password">
          Request a new link
        </Link>
      </section>
    );
  return (
    <section className="account-simple">
      <span className="tiny-label form-eyebrow">YOUR SPACE TO THINK.</span>
      <h1>{kind === "forgot" ? "Let’s get you back in." : "A fresh start."}</h1>
      <p className="auth-subtitle">
        {kind === "forgot" ? "Enter your email to request a password reset." : "Choose a new password for your account."}
      </p>
      {sent ? (
        <div role="status" className="auth-result">
          {sentNote || "If an account can receive a reset email, instructions will arrive shortly. Check your inbox and spam folder."}
        </div>
      ) : (
        <form onSubmit={submit}>
          <fieldset disabled={busy}>
            {kind === "forgot" && <EmailField value={email} onChange={setEmail} />}{" "}
            {kind === "reset" && (
              <>
                <PasswordField
                  label="New password"
                  value={password}
                  onChange={setPassword}
                  confirm
                />
                <PasswordChecklist password={password} email={email} />
                <PasswordField
                  id="confirm-password"
                  label="Confirm password"
                  value={confirm}
                  onChange={setConfirm}
                  confirm
                />
              </>
            )}
            <button type="submit" className="btn primary submit-button">
              {busy
                ? "Please wait…"
                : kind === "forgot"
                  ? "Send reset link"
                  : "Reset password"}
            </button>
          </fieldset>
        </form>
      )}
      <ErrorMessage error={error} />
      <Link className="switch-mode" href="/signin">
        Back to sign in
      </Link>
    </section>
  );
}


/** Where a signed-in account waits while it is reviewed, or learns it wasn't
 *  approved. An approved account is sent on to the workspace. */
export function ReviewStatus() {
  return <AuthFrame><ReviewBody /></AuthFrame>;
}
function ReviewBody() {
  const router = useRouter();
  const [state, setState] = useState<{ status: string; email: string } | null>(null),
    [error, setError] = useState(""),
    [checking, setChecking] = useState(false),
    [invites, setInvites] = useState<InvitationForMe[]>([]),
    [inviteError, setInviteError] = useState(""),
    [accepting, setAccepting] = useState(false),
    [joined, setJoined] = useState<{ name: string; orgId: string } | null>(null);
  const waitForServer = useServer();
  // One accept at a time: a double click sends one request.
  const accept = async (inv: InvitationForMe) => {
    if (accepting) return;
    setAccepting(true); setInviteError("");
    try { const r = await acceptInvitation(inv.id); setJoined({ name: inv.org_name, orgId: r.org_id }); }
    catch (err) { setInviteError(invitationOutcome((err as ApiError).code, (err as Error).message).title); void check(); }
    finally { setAccepting(false); }
  };
  // The loader covers the first check; once it has gone, a later check
  // ("Check again") reports on the page itself.
  const [loaderGone, setLoaderGone] = useState(false);
  const check = useCallback(async () => {
    setChecking(true);
    setError("");
    try {
      await waitForServer();
      const me = await getMe();
      if (me.status === "approved" || me.status === "member_only") { router.replace("/home"); return; }
      // A person invited to an organization can accept right here, before their own account is approved.
      try { setInvites((await listMyInvitations()).invitations); }
      catch (err) { setInviteError(isCancelled(err) ? "" : "Your invitations could not be checked right now."); }
      setState({ status: me.status, email: me.email });
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) { router.replace("/signin"); return; }
      if (!isCancelled(err)) setError((err as Error).message);
    } finally { setChecking(false); }
  }, [router, waitForServer]);
  useEffect(() => { void check(); }, [check]);
  const signOut = async () => { await adapter.signOut(); router.replace("/signin"); };
  const declined = state?.status === "declined";
  if (joined) return (
    <section className="account-simple review-page" aria-live="polite">
      <span className="tiny-label form-eyebrow">YOU&rsquo;RE IN.</span>
      <h1>Welcome to Citely</h1>
      <p className="auth-subtitle">You joined <strong>{joined.name}</strong>. Your own workspace stays under review; the organization&rsquo;s library is open to you now.</p>
      <a className="btn primary submit-button" href={`${asset("/studio.html")}?org=${encodeURIComponent(joined.orgId)}`}>Open {joined.name} <span>↗</span></a>
    </section>
  );
  return (
    <section className="account-simple review-page" aria-live="polite">
      {!loaderGone && <CitelyLoader kind="review" ready={!!state} error={error || undefined} onRetry={() => void check()} onDone={() => setLoaderGone(true)} />}
      {state && (<>
        <span className="tiny-label form-eyebrow">{declined ? "YOUR ACCOUNT." : "ALMOST THERE."}</span>
        <h1>{declined ? "Your account wasn’t approved this time." : "Your account is under review."}</h1>
        <p className="auth-subtitle">
          {declined
            ? <>Citely is in a limited preview, and we&rsquo;re opening it step by step. You can still explore the interactive demo. Think this was a mistake? Write to <a href="mailto:hello@citelyapp.tech">hello@citelyapp.tech</a>.</>
            : <>We&rsquo;ll email you at <strong>{state.email}</strong> as soon as it&rsquo;s approved. Until then, try the interactive demo with sample files.</>}
        </p>
        {invites.map((inv) => (
          <div className="org-review-invite" key={inv.id}>
            <strong>{inv.org_name}</strong>
            <span>Invited by {inv.invited_by_name || inv.invited_by || "someone"} · {expiresText(inv.expires_at)}</span>
            <button className="btn primary" disabled={accepting} onClick={() => void accept(inv)}>Accept</button>
          </div>
        ))}
        {inviteError && <div className="org-review-invite"><p role="alert">{inviteError}</p></div>}
        <a className="btn primary submit-button" href={asset("/demo.html")}>Try the demo <span>↗</span></a>
        <button className="switch-mode" onClick={check} disabled={checking}>{checking ? "Checking…" : "Check again"}</button>
        <button className="switch-mode" onClick={signOut}>Sign out</button>
      </>)}
      {loaderGone && <ErrorMessage error={error} />}
    </section>
  );
}
