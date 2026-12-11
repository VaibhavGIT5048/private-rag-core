"use client";
import { useCallback, useEffect, useState, useRef, type FormEvent } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { AuthShell, Ico, Heading, ModeSwitch, Providers, Or, Field, Cta, Links, Glyph, buddyAsk } from "./AuthDesign";
import { adapter, landingFor, needsCode, type CodeChallenge, type Session } from "@/lib/adapter";
import { ApiError, getMe, SIGNIN_NOTICE_KEY, listMyInvitations, acceptInvitation, type InvitationForMe } from "@/services/api";
import { invitationOutcome, expiresText } from "@/lib/org-people.mjs";
import { OPEN_SIGNUP, asset } from "@/config";
import { ensureReachable, markServerUnknown, ReachCancelledError } from "@/lib/reach";
import CitelyLoader from "./CitelyLoader";
import { useSession } from "./Shell";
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

/** pwField: the design's password input with its Show/Hide eye. */
function PwField({ id, label, value, onChange, placeholder, autoComplete, minLength }: { id: string; label: string; value: string; onChange: (v: string) => void; placeholder: string; autoComplete: string; minLength?: number }) {
  const [show, setShow] = useState(false);
  return (
    <Field id={id} label={label} type={show ? "text" : "password"} value={value} onChange={onChange} placeholder={placeholder} autoComplete={autoComplete} maxLength={128} minLength={minLength}>
      <button className="ibtn" type="button" aria-label={(show ? "Hide " : "Show ") + label.toLowerCase()} aria-pressed={show} onClick={() => { buddyAsk(show ? "privacy" : "peek"); setShow(!show); }}>
        <Ico k="eye" />
      </button>
    </Field>
  );
}
/** The design's strength bars and rule list under a new password (the rules and the verdict are the server's). */
function PwRules({ password, email }: { password: string; email: string }) {
  const checks = passwordChecks(password, email), ok = checks.filter((c) => c.ok).length;
  const verdict = passwordStrength(password, email), s = !password ? 0 : verdict === "weak" ? 1 : verdict === "fair" ? 3 : 4;   // the server's rules decide; the bars only show the verdict
  return (
    <>
      <div className="strength" data-s={s} aria-hidden="true"><i /><i /><i /><i /></div>
      <div className="checklist" aria-live="polite"><ul>{checks.map((c) => <li key={c.id} className={c.ok ? "ok" : ""}><span className="tick"><Ico k="check" small /></span>{c.label}</li>)}</ul></div>
    </>
  );
}
function ErrorNote({ error }: { error: string }) {
  return error ? <div className="notice err auth-result" role="alert"><Ico k="alert" /><div>{error}</div></div> : null;
}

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
/** Someone the server confirms as signed in never sees this form: at load, and when Back brings the page back from the
 *  back-forward cache, the page goes on to where a sign-in would have taken them, replacing its own history entry.
 *  Only GET /me's answer counts (never the record this browser keeps), and a page that says why the session ended
 *  (?reason=suspended) stays. A form being filled in when the answer comes still goes on: that person is signed in. */
function useSignedInGoesOn(stay: boolean, router: ReturnType<typeof useRouter>) {
  useEffect(() => {
    if (stay) return;
    let live = true;
    const check = () => { void adapter.confirmedSession().then(s => { if (live && s) router.replace(landingFor(s)); }, () => {}); };
    const restored = (e: PageTransitionEvent) => { if (e.persisted) check(); };
    check();
    window.addEventListener("pageshow", restored);
    return () => { live = false; window.removeEventListener("pageshow", restored); };
  }, [stay, router]);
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
  const digits = Array.from({ length: 6 }, (_, i) => code[i] ?? "");
  const boxes = useRef<(HTMLInputElement | null)[]>([]);
  const setDigits = (next: string) => { setCode(next.replace(/\D/g, "").slice(0, 6)); };
  const typed = (i: number, raw: string) => {
    const clean = raw.replace(/\D/g, "");
    if (!clean) { setDigits(code.slice(0, i) + code.slice(i + 1)); return; }
    // a pasted or auto-filled code arrives in one box and spreads over the rest
    const next = (code.slice(0, i) + clean + code.slice(i + 1)).slice(0, 6);
    setDigits(next);
    boxes.current[Math.min(5, i + clean.length)]?.focus();
  };
  const keyed = (i: number, e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Backspace" && !digits[i] && i > 0) { setDigits(code.slice(0, i - 1)); boxes.current[i - 1]?.focus(); }
    if (e.key === "ArrowLeft" && i > 0) boxes.current[i - 1]?.focus();
    if (e.key === "ArrowRight" && i < 5) boxes.current[i + 1]?.focus();
  };
  const clock = (n: number) => `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;
  return (
    <>
      <Heading k="Confirm it’s you." title="Enter your code." sub={<>Enter the 6-digit code we sent to <strong>{sentTo}</strong>.</>} />
      <form className="auth-form" onSubmit={submit} style={{ display: "grid", gap: 14 }}>
        <fieldset disabled={busy} style={{ display: "contents" }}>
          <div className="otp" role="group" aria-label="6-digit code">
            {digits.map((d, i) => (
              <input key={i} ref={(el) => { boxes.current[i] = el; }} id={i === 0 ? "login-code" : undefined} className={d ? "filled" : ""} inputMode="numeric" maxLength={i === 0 ? 6 : 1} aria-label={`Digit ${i + 1}`}
                autoComplete={i === 0 ? "one-time-code" : "off"} autoFocus={i === 0} value={d} onChange={(e) => typed(i, e.target.value)} onKeyDown={(e) => keyed(i, e)}
                onPaste={(e) => { e.preventDefault(); typed(0, e.clipboardData.getData("text")); }} onFocus={(e) => e.target.select()} />
            ))}
          </div>
          <label style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13.5 }}>
            <button type="button" className="switch" role="switch" aria-checked={trust} aria-label="Trust this browser for 30 days" onClick={() => setTrust(!trust)} />
            Trust this browser for 30 days
          </label>
          <div className="callout"><Ico k="info" /><div>Don’t switch this on for a shared or public computer. No email yet? Check your spam folder.</div></div>
          <button type="submit" className="btn primary cta submit-button" disabled={code.length !== 6} data-busy={busy ? "true" : undefined}>{busy ? "Please wait…" : <>Verify <Ico k="arrow" /></>}</button>
        </fieldset>
      </form>
      <ErrorNote error={error} />
      <Links>
        <button type="button" disabled={busy || cooldown > 0} onClick={resend} aria-live="polite">{cooldown ? `Send a new code in ${clock(cooldown)}` : "Send a new code"}</button>
        <button type="button" disabled={busy} onClick={onCancel}>Use another account</button>
      </Links>
    </>
  );
}

/** What the emailed sign-up link opens: choose a password for the address the link was sent to. The token is read from
 *  the address fragment and removed from the address at once. Looking at the page uses nothing and signs nobody in;
 *  choosing a password uses the link and creates the account, and nobody is signed in by that either: the person goes
 *  on to the normal sign-in (password, then the code emailed to them). */
/** What the emailed sign-up link opens (the design's "Choose your password", "Account created" and "Link expired"). */
export function SignupLinkPage() {
  return <AuthShell><SignupLinkBody /></AuthShell>;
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
      <>
        <Glyph k="alert" tone="red" />
        <Heading k="One more step." title="This link is invalid or has expired." sub={error || "Links work once and expire after an hour. Request a new one and use the latest email."} />
        <Link className="btn primary cta" href="/signin?mode=signup">Request a new link <Ico k="arrow" /></Link>
        <Links><Link href="/signin">Back to sign in</Link></Links>
      </>
    );
  if (view === "done")
    return (
      <>
        <Glyph k="check" tone="green" />
        <Heading k="You’re set." title="Account created." sub={<>Sign in with <strong>{email}</strong> and your new password.{OPEN_SIGNUP ? "" : " We review new accounts and email you when you’re in."}</>} />
        <Link className="btn primary cta" href="/signin">Go to sign in <Ico k="arrow" /></Link>
      </>
    );
  return (
    <>
      <Heading k="Almost there." title="Choose your password." sub={<>For <strong>{email}</strong>.</>} />
      <form className="auth-form" onSubmit={submit} style={{ display: "grid", gap: 14 }}>
        <fieldset disabled={busy} style={{ display: "contents" }}>
          <PwField id="password" label="Password" value={password} onChange={setPassword} placeholder="At least 12 characters" autoComplete="new-password" minLength={12} />
          <PwRules password={password} email={email} />
          <PwField id="confirm-password" label="Confirm password" value={confirm} onChange={setConfirm} placeholder="Type it again" autoComplete="new-password" minLength={12} />
          <button type="submit" className="btn primary cta submit-button" disabled={passwordStrength(password, email) === "weak"} data-busy={busy ? "true" : undefined}>{busy ? "Please wait…" : <>Create account <Ico k="arrow" /></>}</button>
        </fieldset>
      </form>
      <ErrorNote error={error} />
    </>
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
    [linkAskedFor, setLinkAskedFor] = useState(""),       // the address a sign-up link was asked for
    [resendWait, setResendWait] = useState(0);
  const signup = mode === "signup";
  const [suspended, setSuspended] = useState(query.get("reason") === "suspended");
  useSignedInGoesOn(query.get("reason") === "suspended", router);
  // Signed out by a suspension while in the workspace: the note says why.
  useEffect(() => {
    try {
      if (sessionStorage.getItem(SIGNIN_NOTICE_KEY) === "suspended") setSuspended(true);
      sessionStorage.removeItem(SIGNIN_NOTICE_KEY);
    } catch { /* private browsing */ }
  }, []);
  useEffect(() => {
    if (resendWait <= 0) return;
    const t = setTimeout(() => setResendWait((n) => Math.max(0, n - 1)), 1000);
    return () => clearTimeout(t);
  }, [resendWait]);
  const arrive = (session: Session) => { buddyAsk("cheer", "Welcome back!"); setSession(session); router.replace(landingFor(session)); };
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
        setResendWait(60);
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
      // Replaced, not added: Back from the workspace must not land on this form again.
      window.location.replace(target.href);
    } catch (err) {
      if (!isCancelled(err)) setError((err as Error).message);
      inFlight.current = false;
      setBusy(false);
    }
  };
  const resendLink = () => {
    if (inFlight.current || !linkAskedFor) return;
    inFlight.current = true; setBusy(true); setError("");
    adapter.signUp(linkAskedFor, "").then(() => setResendWait(60)).catch((err) => { if (!isCancelled(err)) setError((err as Error).message); }).finally(() => { inFlight.current = false; setBusy(false); });
  };
  const clock = (n: number) => `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;
  return (
    <AuthShell>
      {challenge ? (
        <CodeStep challenge={challenge} onDone={arrive} onCancel={() => { setChallenge(null); setPassword(""); }} />
      ) : linkAskedFor ? (
        <>
          <Glyph k="mail" />
          <Heading k="One more step." title="Check your inbox." sub={<>We sent a link to <strong>{linkAskedFor}</strong>. Open it on this device to finish creating your account.</>} />
          <div className="callout"><Ico k="clock" /><div>No email yet? Check your spam folder. Earlier links keep working until they expire.</div></div>
          {error && <ErrorNote error={error} />}
          <div className="row" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {!TURNSTILE_SITE_KEY && (
              <button type="button" className="btn" id="resend" disabled={busy || resendWait > 0} onClick={resendLink} aria-live="polite"><Ico k="refresh" /><span>{resendWait > 0 ? `Resend in ${clock(resendWait)}` : "Resend link"}</span></button>
            )}
            <button type="button" className="btn ghost" onClick={() => setLinkAskedFor("")}>Use a different address</button>
          </div>
        </>
      ) : (
        <>
          <Heading k={signup ? "New to Citely." : "Welcome back."} title={signup ? "Create your account." : "Sign in to Citely."}
            sub={signup ? (OPEN_SIGNUP ? "Create your account and start right away." : "We review new accounts and email you as soon as you’re in.") : "Back to better thinking."} />
          <ModeSwitch mode={mode} busy={busy} onSwitch={switchMode} />
          {signup && (
            <div className="callout"><Ico k="info" /><div><strong>Personal email</strong> (Gmail, Outlook, iCloud…)? Continue with Google or GitHub. <strong>Work email?</strong> Enter it below and we’ll email you a link to finish.</div></div>
          )}
          {suspended && !signup && <ErrorNote error="This account is suspended. If you think this is a mistake, contact hello@citelyapp.tech." />}
          <Providers busy={busy} onPick={oauth} />
          <Or>{signup ? "or sign up with a work email" : "or sign in with email"}</Or>
          <form className="auth-form" onSubmit={submit} style={{ display: "grid", gap: 14 }}>
            <fieldset disabled={busy} style={{ display: "contents" }}>
              <Field id="email" label="Email address" type="email" autoComplete="email" placeholder="you@company.com" value={email} onChange={setEmail} maxLength={254} />
              {signup && looksPersonal(email) && (
                <div className="callout" role="status"><Ico k="info" /><div>That’s a personal address: please use <strong>Continue with Google</strong> or <strong>GitHub</strong> above. Email and password sign-up is for work addresses.</div></div>
              )}
              {signup ? (
                <Turnstile onToken={setCaptcha} resetKey={captchaReset} onError={setError} />
              ) : (
                <>
                  <PwField id="password" label="Password" value={password} onChange={setPassword} placeholder="Your password" autoComplete="current-password" />
                  <Links end><Link href="/forgot-password">Forgot password?</Link></Links>
                </>
              )}
              <button className="btn primary cta submit-button" type="submit" disabled={signup && (looksPersonal(email) || (!!TURNSTILE_SITE_KEY && !captcha))} data-busy={busy ? "true" : undefined}>
                {busy ? "Please wait…" : <>{signup ? "Send me a link" : "Sign in"} <Ico k="arrow" /></>}
              </button>
            </fieldset>
          </form>
          <ErrorNote error={error} />
          {signup && (
            <Links>
              <button type="button" disabled={busy} onClick={() => switchMode("signin")}>Already have an account? Sign in</button>
              {!OPEN_SIGNUP && <Link href="/try-demo/">Request demo access ↗</Link>}
            </Links>
          )}
        </>
      )}
    </AuthShell>
  );
}

export function AccountPage(props: { kind: "forgot" | "reset" | "callback" }) {
  // the OAuth callback shows its own progress; the others sit in the sign-in frame
  return props.kind === "callback" ? <AccountBody {...props} /> : <AuthShell><AccountBody {...props} /></AuthShell>;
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
      <AuthShell>
        <CodeStep challenge={challenge} onDone={arrive} onCancel={() => router.replace("/signin")} />
      </AuthShell>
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
      <>
        <Glyph k="alert" tone="red" />
        <Heading k="One more step." title="This link is invalid." sub="Links work once and expire after an hour. Request a new one and use the latest email." />
        <Link className="btn primary cta" href="/forgot-password">Request a new link <Ico k="arrow" /></Link>
        <Links><Link href="/signin">Back to sign in</Link></Links>
      </>
    );
  return (
    <>
      <Heading k={kind === "forgot" ? "Your space to think." : "Almost there."} title={kind === "forgot" ? "Let’s get you back in." : "A fresh start."}
        sub={kind === "forgot" ? "Enter your email and we’ll send you a link to choose a new password." : "Choose a new password for your account."} />
      {sent ? (
        <div role="status" className="callout auth-result"><Ico k="mail" /><div>{sentNote || "If an account can receive a reset email, instructions will arrive shortly. Check your inbox and spam folder."}</div></div>
      ) : (
        <form className="auth-form" onSubmit={submit} style={{ display: "grid", gap: 14 }}>
          <fieldset disabled={busy} style={{ display: "contents" }}>
            {kind === "forgot" && <Field id="email" label="Email address" type="email" autoComplete="email" placeholder="you@company.com" value={email} onChange={setEmail} maxLength={254} />}
            {kind === "reset" && (
              <>
                <PwField id="password" label="New password" value={password} onChange={setPassword} placeholder="At least 12 characters" autoComplete="new-password" minLength={12} />
                <PwRules password={password} email={email} />
                <PwField id="confirm-password" label="Confirm password" value={confirm} onChange={setConfirm} placeholder="Type it again" autoComplete="new-password" minLength={12} />
              </>
            )}
            <button type="submit" className="btn primary cta submit-button" data-busy={busy ? "true" : undefined}>
              {busy ? "Please wait…" : <>{kind === "forgot" ? "Send reset link" : "Reset password"} <Ico k="arrow" /></>}
            </button>
          </fieldset>
        </form>
      )}
      <ErrorNote error={error} />
      <Links><Link href="/signin">Back to sign in</Link></Links>
    </>
  );
}

/** Where a signed-in account waits while it is reviewed, or learns it wasn't
 *  approved. An approved account is sent on to the workspace. */
export function ReviewStatus() {
  return <AuthShell><ReviewBody /></AuthShell>;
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
    <>
      <Glyph k="check" tone="green" />
      <Heading k="You’re in." title="Welcome to Citely" sub={<>You joined <strong>{joined.name}</strong>. Your own workspace stays under review; the organization’s library is open to you now.</>} />
      <a className="btn primary cta" href={`${asset("/studio.html")}?org=${encodeURIComponent(joined.orgId)}`}>Open {joined.name} <Ico k="arrow" /></a>
    </>
  );
  return (
    <>
      {!loaderGone && <CitelyLoader kind="review" ready={!!state} error={error || undefined} onRetry={() => void check()} onDone={() => setLoaderGone(true)} />}
      {state && (<>
        <Heading k={declined ? "Your account." : "Almost there."} title={declined ? "Your account wasn’t approved this time." : "Your account is under review."}
          sub={declined
            ? <>Citely is in a limited preview, and we’re opening it step by step. You can still explore the interactive demo. Think this was a mistake? Write to <a href="mailto:hello@citelyapp.tech">hello@citelyapp.tech</a>.</>
            : <>We’ll email you at <strong>{state.email}</strong> as soon as it’s approved.</>} />
        {!declined && (
          <div className="steps">
            <div className="step done"><span className="dot"><Ico k="check" small /></span><span className="t"><strong>Account created</strong><small>Done</small></span></div>
            <div className="step now"><span className="dot" /><span className="t"><strong>Under review</strong><small>Usually within a day</small></span></div>
            <div className="step"><span className="dot" /><span className="t"><strong>Approved</strong><small>We email you, then you can start</small></span></div>
          </div>
        )}
        {invites.map((inv) => (
          <div className="card" key={inv.id} style={{ boxShadow: "var(--shadow-low)" }}>
            <div className="ncard-head"><div className="nm"><strong>{inv.org_name} invited you</strong><small>Invited by {inv.invited_by_name || inv.invited_by || "someone"} · {expiresText(inv.expires_at)}</small></div></div>
            <div className="row"><button className="btn sm primary" disabled={accepting} onClick={() => void accept(inv)}>Accept</button></div>
          </div>
        ))}
        {inviteError && <div className="card"><p role="alert">{inviteError}</p></div>}
        <div className="row" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <a className="btn primary" href={asset("/demo.html")}>Try the demo <Ico k="arrow" /></a>
          <button className="btn ghost" onClick={check} disabled={checking}>{checking ? "Checking…" : "Check again"}</button>
          <button className="btn ghost" onClick={signOut}>Sign out</button>
        </div>
      </>)}
      {loaderGone && <ErrorNote error={error} />}
    </>
  );
}
