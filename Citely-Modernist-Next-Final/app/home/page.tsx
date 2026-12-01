"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { asset } from "@/config";
import { useSession } from "@/components/Shell";
import CitelyLoader from "@/components/CitelyLoader";
import { siteConfig } from "@/lib/config";
// On the way to the workspace (studio.html): the loader plays here and
// continues on the workspace page, which finishes it once its data is on screen.
export default function Page() {
 const {session, loading} = useSession();
 const router = useRouter();
 useEffect(() => {
  if (loading) return;
  // #86 an invitation email's link: the workspace shows where to accept, after sign-in if the person is signed out first.
  if (new URLSearchParams(location.search).get("invited") === "1") { try { sessionStorage.setItem("citely.invited", "1"); } catch {} }
  if (!session) router.replace("/signin");
  else if (session.acceptedPrivacyVersion === siteConfig.privacyVersion) location.replace(asset('/studio.html'));
 }, [session, loading, router]);
 return !loading && !session ? <div className="status-page">Redirecting to sign in…</div> : <CitelyLoader kind="workspace" />;
}
