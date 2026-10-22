"use client";
import { useEffect, useRef, useState, type FormEvent } from 'react';
import Link from 'next/link';
import {PublicNav, Footer} from './original-plus/Public';
import { ApiError, request } from '@/services/api';
import { ensureAwake } from '@/lib/wake';
import { asset } from '@/config';

/** What the browser remembers about a request that was sent, so coming back later still shows its status. */
type Ticket = { id: string; token: string; email: string };
type Status = 'pending' | 'approved' | 'declined';
const TICKET_KEY = 'citely.demoRequest';
const readTicket = (): Ticket | null => { try { const t = JSON.parse(localStorage.getItem(TICKET_KEY) || 'null'); return t?.id && t?.token ? t : null; } catch { return null; } };
const writeTicket = (t: Ticket | null) => { try { t ? localStorage.setItem(TICKET_KEY, JSON.stringify(t)) : localStorage.removeItem(TICKET_KEY); } catch { /* private browsing: the request still went through */ } };


export function DemoRequest() {
  const preview = process.env.NEXT_PUBLIC_DEMO_PREVIEW === 'true';
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [connecting, setConnecting] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const inFlight = useRef(false);
  const result = useRef<HTMLHeadingElement>(null);
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [status, setStatus] = useState<Status | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);
  const [checkError, setCheckError] = useState('');

  /** Asks the server whether this request was approved. A request it no longer knows is dropped, so the form comes back. */
  async function check(t: Ticket | null = ticket) {
    if (!t || checking) return;
    setChecking(true); setCheckError('');
    try {
      await ensureAwake({});
      const r = await request<{ status: Status }>(`/demo-requests/${encodeURIComponent(t.id)}/status`, { headers: { 'X-Check-Token': t.token }, timeout: 60000, skipAuthRedirect: true });
      setStatus(r.status); setCheckedAt(new Date());
    } catch (e) {
      if (e instanceof ApiError && e.status === 404) { writeTicket(null); setTicket(null); setStatus(null); setSent(false); setError('We couldn\u2019t find that request any more. You can send it again below.'); }
      else setCheckError('We couldn\u2019t reach Citely just now. Please try again in a moment.');
    } finally { setChecking(false); }
  }
  // Coming back later: show the request that was sent, and look at once whether it has been approved.
  useEffect(() => {
    const t = readTicket();
    if (!t) return;
    setTicket(t); setSent(true);
    void check(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const payload = Object.fromEntries(['name','email','phone','comment'].map(key => [key, String(data.get(key) || '').trim()]));
    if (Object.values(payload).some(value => !value)) { setError('Please complete all four fields.'); return; }
    if (!/^[+\d ().-]+$/.test(payload.phone) || payload.phone.replace(/\D/g, '').length < 7) { setError('Please enter a valid phone number, including your country code.'); return; }
    inFlight.current = true; setBusy(true); setError('');
    const signal = (controller.current = new AbortController()).signal;
    try {
      if (!preview) {
        await ensureAwake({signal, onState: state => setConnecting(state === 'waking')});
        const sentRequest = await request<{ request_id?: string; check_token?: string }>('/demo-requests', {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),timeout:60000,skipAuthRedirect:true,signal});
        if (sentRequest.request_id && sentRequest.check_token) {
          const t = { id: sentRequest.request_id, token: sentRequest.check_token, email: payload.email };
          writeTicket(t); setTicket(t); setStatus(null); setCheckedAt(null); setCheckError('');
          void check(t);
        }
      }
      setSent(true);
      requestAnimationFrame(() => result.current?.focus());
    } catch (e) {
      if (signal.aborted) return;
      // A refusal of the details themselves (e.g. a temporary email address) says why;
      // anything else is a delivery problem worth retrying.
      setError(e instanceof ApiError && e.status === 400 ? e.detail
        : 'We could not confirm your request. Your details are still here. Please try again shortly.');
    } finally { inFlight.current = false; if (!signal.aborted) { setBusy(false); setConnecting(false); } }
  }
  return <div className="original-plus" data-design="d"><PublicNav/><section className="demo-request">
    <div className="section-label"><span>CITELY / EARLY ACCESS</span><span>KNOWLEDGE, WITH RECEIPTS.</span></div>
    <div className="demo-request-grid">
      <div className="demo-request-story">
        <span className="tiny-label form-eyebrow">A LITTLE CONTEXT. A BETTER DEMO.</span>
        <h1>Your next<br/>good question<br/>starts <em>here.</em><sup aria-hidden="true">[1]</sup></h1>
        <p>Tell us what you’re working on.<br/>We’ll review your request to try Citely.</p>
        <div className="demo-request-note"><span className="tiny-label">ACCESS, WITH INTENTION.</span><p>We’re opening Citely to a small group of people. Demo access is by approval, so we can learn from the way you work.</p></div>
      </div>
      <div className="demo-request-form auth-form-wrap">
        {sent ? <div className="demo-request-success" role="status">
          <span className="tiny-label form-eyebrow">{preview ? 'PREVIEW COMPLETE' : status === 'approved' ? 'YOU’RE APPROVED' : status === 'declined' ? 'REQUEST REVIEWED' : 'REQUEST RECEIVED'}</span>
          <h2 ref={result} tabIndex={-1}>{preview ? 'That’s the first step.' : status === 'approved' ? 'Welcome to Citely.' : status === 'declined' ? 'Not this time.' : 'Thanks for the context.'}</h2>
          <p className="auth-subtitle">{preview ? 'This is a preview. No personal details were saved or emailed.'
            : status === 'approved' ? 'Your request was approved. Create your account with the email you used and you can start.'
            : status === 'declined' ? 'We can’t open access for this request right now. You can still look around the sample workspace below.'
            : <>Your demo request has been sent for review. Access is not automatic; we’ll email you{ticket ? <> at <strong>{ticket.email}</strong></> : ' at the email you provided'} as soon as it’s approved. While you wait, look around the sample workspace.</>}</p>
          <div className="demo-request-actions">
            {status === 'approved'
              ? <Link className="button primary" href="/signin/?mode=signup" onClick={() => writeTicket(null)}>Create your account <span>↗</span></Link>
              : ticket && status !== 'declined' && <button className="button primary" type="button" onClick={() => void check()} disabled={checking}>{checking ? 'Checking…' : 'Check approval'} <span aria-hidden="true">↻</span></button>}
            <a className="button" href={asset('/demo.html')}>Try it out <span aria-hidden="true">↗</span></a>
            <Link className="button quiet" href="/">Back to Citely <span aria-hidden="true">↗</span></Link>
          </div>
          {ticket && status === 'pending' && !checkError && <p className="demo-request-checked" aria-live="polite">Still under review{checkedAt ? ` · checked ${checkedAt.toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })}` : ''}.</p>}
          {checkError && <p className="auth-result" role="alert">{checkError}</p>}
          {preview && <button className="text-link demo-preview-reset" onClick={() => setSent(false)}>Preview the form again</button>}
        </div> : <>
          <h2>Try Citely.</h2><p className="auth-subtitle">Your files. Your questions. A little about you.</p>
          {preview && <p className="demo-preview-notice">Preview only · This form will not send or save your details.</p>}
          <form onSubmit={submit}>
            <fieldset disabled={busy}>
              <div className="field"><label htmlFor="demo-name">Full name</label><input id="demo-name" name="name" autoComplete="name" placeholder="Your name" required maxLength={100}/></div>
              <div className="field"><label htmlFor="demo-email">Email address</label><input id="demo-email" name="email" type="email" autoComplete="email" placeholder="you@company.com" required maxLength={254}/></div>
              <div className="field"><label htmlFor="demo-phone">Phone number</label><input id="demo-phone" name="phone" type="tel" autoComplete="tel" placeholder="Include country code" required maxLength={40}/></div>
              <div className="field"><label htmlFor="demo-comment">Why would you like to try Citely?</label><textarea id="demo-comment" name="comment" placeholder="Tell us about your documents and what you’d like to do with them." rows={4} required maxLength={2000}/></div>
              <p className="demo-request-privacy">We’ll use these details to review and respond to your demo request. <Link href="/privacy/">Privacy policy ↗</Link></p>
              {error && <p className="auth-result" role="alert">{error}</p>}
              <button className="btn primary submit-button" type="submit">{busy ? connecting ? 'Connecting to Citely…' : 'Sending request…' : 'Request demo access'}<span>↗</span></button>
            </fieldset>
          </form>
        </>}
      </div>
    </div>
  </section><Footer /></div>;
}
