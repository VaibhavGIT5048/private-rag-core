"use client";
import { useEffect } from 'react';
import Link from 'next/link';
import { asset } from '@/config';

// Keep old bookmarks useful after retiring the public demo form.
export function TryDemo() {
  useEffect(() => { location.replace(asset('/signin/') + '?mode=signup'); }, []);
  return (
    <section className="account-simple">
      <h1>Sign up for Citely</h1>
      <Link className="btn primary submit-button" href="/signin/?mode=signup">Create an account <span>↗</span></Link>
    </section>
  );
}
