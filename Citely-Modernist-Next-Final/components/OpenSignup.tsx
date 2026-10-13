"use client";
import { useEffect } from 'react';
import Link from 'next/link';
import { OPEN_SIGNUP, asset } from '@/config';
import { DemoRequest } from './DemoRequest';

/** /try-demo/ in an environment where sign-up is open (the hackathon site):
 *  there is nothing to request, so visitors go straight to creating an account. */
export function OpenSignup() {
  useEffect(() => { location.replace(asset('/signin/') + '?mode=signup'); }, []);
  return (
    <section className="account-simple">
      <span className="tiny-label form-eyebrow">SIGN-UP IS OPEN.</span>
      <h1>No request needed here.</h1>
      <p className="auth-subtitle">Create an account and start with your own files right away.</p>
      <Link className="btn primary submit-button" href="/signin/?mode=signup">Create an account <span>↗</span></Link>
    </section>
  );
}

/** /try-demo/: the demo request where accounts are reviewed, straight to sign-up where they are not. */
export function TryDemo() {
  return OPEN_SIGNUP ? <OpenSignup /> : <DemoRequest />;
}
