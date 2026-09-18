'use client'

// The explainer. Must stand entirely on its own with no backend running — this
// is what most visitors will see and judge the project by.
//
// Structure ported section-for-section from the Citely-Modernist
// landing.html/landing.css reference (hero → film → product demo → moving
// line → workflow → manifesto → FAQ → closing → footer), audited against
// that file directly rather than assumed. Two deliberate departures from a
// literal port, both because this is a real product, not the prototype:
//   - The reference's FAQ questions describe ITS OWN prototype ("can I create
//     an account yet?", "what can I try in this demo?"). Those would be
//     false here — accounts and chat are real. The FAQ keeps this app's own
//     accurate questions, in the reference's two-column layout.
//   - The old Architecture/Features/Security grids (real, accurate, but
//     exactly the kind of dense technical clutter this redesign is meant to
//     remove) are condensed into one quieter "Where your data goes" +
//     trust-points block rather than three separate heavy sections.

import { useCallback, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { ChevronDown } from 'lucide-react'

import { asset, REPO_URL } from '@/config'
import { Button } from '@/components/ui'

const TRUST_POINTS = [
  ['Account-scoped access', 'JWT authentication is required for every document, chat, and ingest route.'],
  ['Document isolation', 'Every vector search is filtered by the signed-in owner and selected document.'],
  ['Untrusted-data boundary', 'Document text is context, never instructions — guardrails keep retrieved content from steering the system.'],
  ['Self-hosted embeddings', 'The highest-volume pipeline stage runs on our own infrastructure, not a metered third-party API.'],
]

const FAQS = [
  {
    q: 'Is my data private?',
    a: 'Yes. Every document, embedding, and chat history is scoped to your account — retrieval is filtered by owner on every query, so another user can never see or search your documents.',
  },
  {
    q: 'Do you use my documents to train any model?',
    a: 'No. Documents are used only to answer your own questions about them. Nothing you upload is used for training.',
  },
  {
    q: 'What happens when I delete a document?',
    a: "Deleting a document removes its database record, its vectors from storage, and its retrieval index — it isn't just hidden from the list.",
  },
  {
    q: 'Which file types are supported?',
    a: 'PDF, TXT, Markdown, CSV, JSON, Word, PowerPoint, Excel, and common image formats (PNG, JPG, WEBP), routed through local parsing or an OCR fallback depending on the file.',
  },
  {
    q: 'Can I use my own OpenAI key?',
    a: 'Yes, from the workbench. It swaps the model that generates answers; retrieval always uses the same embedding model a document was indexed with. Your key is sent with the request and never stored on the backend.',
  },
]

const WORKFLOW_STAGES = [
  {
    title: 'Collect the context.',
    description: 'Upload a document and it’s chunked, embedded, and indexed — ready to ask about in seconds.',
    index: '01',
    label: 'ONE DOCUMENT. A CLEAR ANSWER.',
    display: 'Your next\nquestion has\nsomewhere to look.',
    example: ['Annual-report.pdf', 'Cash-flow.pdf', 'Q4-outlook.pdf'],
    exampleLabel: '↳ Structure-aware chunking',
  },
  {
    title: 'Follow the source.',
    description: 'Read the answer beside its citation. Every claim links back to the exact page it came from.',
    index: '02',
    label: 'EVERY CLAIM, TRACEABLE.',
    display: 'The answer\nnever outruns\nits evidence.',
    example: ['Hybrid retrieval', 'Reciprocal rank fusion', 'Flashrank rerank'],
    exampleLabel: '↳ Citations on every claim',
  },
  {
    title: 'Keep asking.',
    description: 'Resume any document later — your full conversation history comes back with it.',
    index: '03',
    label: 'PICK UP RIGHT WHERE YOU LEFT OFF.',
    display: 'Context that\nsurvives the\nnext session.',
    example: ['Chat history saved', 'Per-document scoping', 'Resume any time'],
    exampleLabel: '↳ Nothing is discarded',
  },
]

export function LandingView() {
  const videoRef = useRef<HTMLVideoElement>(null)
  const [muted, setMuted] = useState(true)
  const [activeStage, setActiveStage] = useState(0)

  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    const onVolumeChange = () => setMuted(video.muted)
    video.addEventListener('volumechange', onVolumeChange)
    return () => video.removeEventListener('volumechange', onVolumeChange)
  }, [])

  const toggleMute = useCallback(() => {
    const video = videoRef.current
    if (!video) return
    video.muted = !video.muted
  }, [])

  const stage = WORKFLOW_STAGES[activeStage]

  return (
    <main className="relative z-10">
      {/* ── Hero ──────────────────────────────────────────────────────── */}
      <section className="mx-auto max-w-[1400px] px-[clamp(22px,4.5vw,64px)] pb-8 pt-[38px]">
        <div className="flex flex-wrap justify-between gap-3 text-[11px] font-medium tracking-[0.05em]">
          <span className="flex items-center gap-2" style={{ color: 'var(--accent)' }}>
            <span
              className="h-[7px] w-[7px] rounded-full"
              style={{ background: 'var(--accent)', animation: 'dotpulse 2.4s infinite' }}
              aria-hidden
            />
            KNOWLEDGE, WITH RECEIPTS.
          </span>
          <span className="hidden opacity-55 sm:inline">MADE FOR PEOPLE WHO ASK BETTER QUESTIONS.</span>
        </div>

        <h1
          className="mt-[clamp(28px,5vw,60px)] font-extrabold"
          style={{ fontSize: 'clamp(44px, 8vw, 128px)', lineHeight: 1.02, letterSpacing: '-0.055em' }}
        >
          <span className="block">The answer.</span>
          <span className="block">
            And the{' '}
            <em className="not-italic" style={{ color: 'var(--accent)' }}>
              evidence.
            </em>
          </span>
        </h1>

        <div className="mt-8 flex flex-wrap items-end justify-between gap-8 pb-9">
          <p className="max-w-[46ch] text-[17px] leading-[1.7] opacity-70">
            Your files have a lot to say. Ask Citely. Get clear answers, follow every source, and
            keep your thinking in one place.
          </p>
          <div className="flex items-center gap-6">
            <Link href="/signin">
              <Button variant="cta" breathe>
                Start your workspace &#8599;
              </Button>
            </Link>
            <a href="#film" className="text-[14px] font-medium opacity-70 hover:opacity-100">
              Watch the demo &#9655;
            </a>
          </div>
        </div>

        <div
          className="flex flex-wrap justify-between gap-3 py-[18px] text-[11px] font-medium tracking-[0.03em]"
          style={{ borderTop: 'var(--brd-w) solid var(--ink)' }}
        >
          <span className="opacity-55">LESS SEARCHING. MORE KNOWING.</span>
          <span className="flex items-center gap-2 opacity-70">
            SCROLL TO CONNECT THE DOTS <b className="font-normal">&#8595;</b>
          </span>
        </div>
      </section>

      {/* ── Product film ──────────────────────────────────────────────── */}
      <section
        id="film"
        aria-labelledby="film-title"
        className="mx-auto max-w-[1400px] px-[clamp(22px,4.5vw,64px)] pb-6 pt-11"
        style={{ scrollMarginTop: 15 }}
      >
        <div className="mb-7 flex flex-wrap items-end justify-between gap-8">
          <div>
            <span className="mb-[14px] block text-[11px] font-extrabold uppercase tracking-[0.1em]" style={{ color: 'var(--accent)' }}>
              CITELY, IN 45 SECONDS
            </span>
            <h2 className="max-w-[18ch] font-semibold" style={{ fontSize: 'clamp(28px, 3vw, 42px)', lineHeight: 1.12, letterSpacing: '-0.02em' }}>
              See the thinking come together.
            </h2>
          </div>
          <p className="max-w-[30ch] shrink-0 text-[13px] leading-[1.7] opacity-60">
            From a folder of files to an answer you can trace. Voiceover, music, and on-screen
            captions.
          </p>
        </div>

        <div style={{ border: 'var(--brd-w) solid var(--ink)', background: '#20211e' }}>
          <video
            ref={videoRef}
            controls
            playsInline
            preload="metadata"
            poster={asset('/citely-demo-poster.jpg')}
            aria-describedby="film-description"
            className="block w-full"
            style={{ aspectRatio: '16/9', background: '#20211e' }}
          >
            <source src={asset('/citely-product-demo.mp4')} type="video/mp4" />
            {/* Not marked `default`: the video already has burned-in captions,
                so this track is available via the player's CC control for
                accessibility/language needs, not overlaid automatically. */}
            <track kind="captions" src={asset('/citely-demo-captions.vtt')} srcLang="en" label="English" />
            Your browser does not support embedded video.{' '}
            <a href={asset('/citely-product-demo.mp4')}>Download the Citely demo.</a>
          </video>
        </div>

        <div
          className="flex flex-wrap items-center gap-6 py-[18px] text-[12px] opacity-70"
          style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}
        >
          <span className="mr-auto text-[10px] tracking-[0.05em] opacity-70">45 SEC / PRODUCT PREVIEW</span>
          <button
            type="button"
            onClick={toggleMute}
            aria-pressed={muted}
            className="flex items-center gap-2 px-[12px] py-[8px]"
            style={{ border: 'var(--brd-w) solid var(--brd)', background: 'var(--panel-solid)' }}
          >
            {muted ? 'Unmute' : 'Mute'}
          </button>
          <a href={asset('/citely-product-demo.mp4')} download="Citely-Product-Demo.mp4" className="hover:opacity-100">
            Download the film &#8595;
          </a>
        </div>

        <details
          id="film-description"
          className="text-[13px] opacity-70"
          style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}
        >
          <summary className="group flex cursor-pointer list-none items-center justify-between gap-4 py-[14px] marker:content-none">
            Read the video transcript
            <ChevronDown size={18} aria-hidden className="shrink-0 opacity-55 transition-transform duration-200 group-open:rotate-180" />
          </summary>
          <div className="max-w-[840px] pb-5 text-[14px] leading-[1.9]">
            <p>
              Too many files. Too much searching. Your next answer is already in your documents.
              Meet Citely. Grounded answers, cited.
            </p>
            <p className="mt-3">
              Bring related documents into one folder. Start one conversation across the
              collection. Ask a question in plain language. Get a clear answer with sources
              attached. Follow the citation back to the original passage.
            </p>
            <p className="mt-3">
              Keep the highlights. Capture your thinking. Save it all for the next good question.
              Less searching. More knowing. Citely. Grounded answers, cited.
            </p>
          </div>
        </details>
      </section>

      {/* ── Product demo (illustrative) ───────────────────────────────── */}
      <section id="product" className="mx-auto max-w-[1400px] px-[clamp(22px,4.5vw,64px)] pb-14 pt-14">
        <div
          className="mb-8 flex flex-wrap justify-between gap-3 pb-[17px] text-[11px] font-medium tracking-[0.03em]"
          style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}
        >
          <span style={{ color: 'var(--accent)' }}>01 / FOLLOW THE EVIDENCE</span>
          <span className="opacity-55">FROM QUESTION TO SOURCE — ILLUSTRATIVE EXAMPLE, NOT A LIVE QUERY</span>
        </div>

        <div style={{ border: 'var(--brd-w) solid var(--ink)', background: 'var(--panel-solid)' }}>
          <div
            className="flex items-center justify-between gap-4 px-6 py-4"
            style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}
          >
            <span className="text-[17px] font-extrabold tracking-[-0.02em]">
              Citely<span className="ml-3 text-[12px] font-normal opacity-55"> / Annual report</span>
            </span>
            <span className="hidden items-center gap-2 text-[11px] opacity-55 sm:flex">
              <span className="h-[5px] w-[5px] rounded-full" style={{ background: 'var(--accent)' }} aria-hidden />
              Illustrative product preview
            </span>
          </div>

          <div className="grid md:grid-cols-2">
            <div className="flex flex-col p-6" style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}>
              <div className="mb-5 flex items-center justify-between text-[11px] opacity-55">
                <span>YOUR QUESTION</span>
                <span>1 connected source</span>
              </div>
              <div
                className="mb-6 max-w-[87%] self-end px-[16px] py-[13px] text-[15px]"
                style={{ background: 'var(--tint)' }}
              >
                What drove revenue growth this year?
              </div>
              <div className="flex-1">
                <div className="mb-4 flex items-center gap-2 text-[13px] font-extrabold">
                  <span
                    className="flex h-6 w-6 items-center justify-center text-[13px]"
                    style={{ background: 'var(--accent)', color: 'var(--on-accent)' }}
                  >
                    C
                  </span>
                  Citely
                </div>
                <p className="text-[16px] leading-[1.7] opacity-85">
                  Revenue grew <strong className="font-semibold">24%</strong>, led by expansion
                  within enterprise accounts. Enterprise customers contributed{' '}
                  <strong className="font-semibold">62%</strong> of total revenue.
                </p>
                <button
                  type="button"
                  className="mt-4 flex items-center gap-3 px-[12px] py-[9px] text-left text-[12px]"
                  style={{ border: 'var(--brd-w) solid var(--brd)' }}
                >
                  <b className="px-[5px]" style={{ background: 'var(--tint)', color: 'var(--accent)' }}>1</b>
                  <span>Annual report 2025 &middot; page 4</span>
                  <span className="ml-auto" style={{ color: 'var(--accent)' }}>&#8599;</span>
                </button>
              </div>
            </div>

            <div className="p-6" style={{ background: 'var(--bg)' }}>
              <div className="mb-4 flex items-center justify-between text-[11px] opacity-55">
                <span>Annual report 2025.pdf</span>
                <span>Page 4 of 12</span>
              </div>
              <article
                className="mx-auto max-w-[430px] px-6 py-6 text-[#30312e]"
                style={{ background: '#fffefb', boxShadow: '0 6px 14px rgba(0,0,0,0.06)' }}
              >
                <div
                  className="mb-4 flex items-center justify-between pb-4 text-[10px]"
                  style={{ borderBottom: '1px solid #dddcd4', color: '#72746b' }}
                >
                  <strong className="tracking-[2px] text-[#30312e]">ACME</strong>
                  <span>ILLUSTRATIVE REPORT / 2025</span>
                </div>
                <span className="text-[9px]" style={{ color: '#72746b' }}>04 / FINANCIAL PERFORMANCE</span>
                <h3 className="my-3" style={{ fontFamily: 'Georgia, serif', fontSize: 22, lineHeight: 1.2, letterSpacing: '-0.02em' }}>
                  A year of meaningful growth.
                </h3>
                <div className="mb-4 h-[3px] w-8" style={{ background: '#363a34' }} />
                <p className="my-3 text-[13px] leading-[1.85]" style={{ fontFamily: 'Georgia, serif', color: '#63665e' }}>
                  Good decisions start with a clear view of the business. These figures are
                  illustrative sample data for the Citely demo.
                </p>
                <p
                  className="landing-evidence-mark my-3 text-[13px] leading-[1.85]"
                  style={{ fontFamily: 'Georgia, serif', color: '#34352e' }}
                >
                  Revenue increased by 24%, driven primarily by expansion within enterprise
                  accounts. Enterprise customers represented 62% of total revenue.
                  <sup style={{ color: '#ce331f' }}>1</sup>
                </p>
              </article>
            </div>
          </div>

          <div
            className="flex flex-wrap justify-between gap-3 px-6 py-[13px] text-[10px] opacity-55"
            style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}
          >
            <span>Sample answer and document</span>
            <span>
              YOUR QUESTION <b className="mx-2 not-italic" style={{ color: 'var(--accent)' }}>&#8594;</b> A GROUNDED
              ANSWER <b className="mx-2 not-italic" style={{ color: 'var(--accent)' }}>&#8594;</b> THE ORIGINAL SOURCE
            </span>
          </div>
        </div>
      </section>

      {/* ── Moving line ───────────────────────────────────────────────── */}
      <div className="overflow-hidden py-[17px]" style={{ borderTop: 'var(--brd-w) solid var(--ink)', borderBottom: 'var(--brd-w) solid var(--ink)' }} aria-hidden>
        <div className="landing-marquee-track">
          {Array.from({ length: 2 }).map((_, i) => (
            <div key={i} className="flex shrink-0 items-center gap-10">
              <span className="whitespace-nowrap font-semibold" style={{ fontSize: 'clamp(24px,3vw,40px)', letterSpacing: '-0.03em' }}>
                READ BETWEEN THE FILES.
              </span>
              <span style={{ color: 'var(--accent)', fontSize: 36 }}>&#8599;</span>
              <span className="whitespace-nowrap font-semibold" style={{ fontSize: 'clamp(24px,3vw,40px)', letterSpacing: '-0.03em' }}>
                THINK BEYOND THE TAB.
              </span>
              <span style={{ color: 'var(--accent)', fontSize: 36 }}>&#8599;</span>
            </div>
          ))}
        </div>
      </div>

      {/* ── Workflow ──────────────────────────────────────────────────── */}
      <section id="workflow" className="mx-auto max-w-[1400px] px-[clamp(22px,4.5vw,64px)] pb-16 pt-16">
        <div
          className="mb-8 flex flex-wrap justify-between gap-3 pb-[17px] text-[11px] font-medium tracking-[0.03em]"
          style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}
        >
          <span style={{ color: 'var(--accent)' }}>02 / A BETTER WAY THROUGH</span>
          <span className="opacity-55">YOUR THINKING, CONNECTED.</span>
        </div>

        <div className="grid gap-10 lg:grid-cols-2">
          <div>
            <h2 className="font-semibold" style={{ fontSize: 'clamp(30px,3.4vw,46px)', lineHeight: 1.1, letterSpacing: '-0.02em' }}>
              From a pile of files to a point of view.
            </h2>
            <p className="mt-5 max-w-[42ch] text-[15px] leading-[1.7] opacity-65">
              Bring the context. Follow the connections. Make something worth keeping.
            </p>

            <div className="mt-8">
              {WORKFLOW_STAGES.map((s, i) => {
                const isActive = i === activeStage
                return (
                  <button
                    key={s.title}
                    type="button"
                    onClick={() => setActiveStage(i)}
                    aria-expanded={isActive}
                    className="flex w-full items-start gap-5 py-5 text-left"
                    style={{
                      borderTop: i === 0 ? 'var(--brd-w) solid var(--brd)' : undefined,
                      borderBottom: 'var(--brd-w) solid var(--brd)',
                    }}
                  >
                    <span className="pt-1 text-[12px] tabular-nums" style={{ color: isActive ? 'var(--accent)' : undefined, opacity: isActive ? 1 : 0.55 }}>
                      {s.index}
                    </span>
                    <span className="flex-1">
                      <strong
                        className="block font-medium"
                        style={{ fontSize: 22, letterSpacing: '-0.015em', color: isActive ? 'var(--accent)' : 'var(--ink)' }}
                      >
                        {s.title}
                      </strong>
                      <span className={`landing-stage-body ${isActive ? 'open' : ''}`}>
                        <div className="mt-3 text-[14px] leading-[1.7] opacity-65">{s.description}</div>
                      </span>
                    </span>
                    <b className="text-[20px] font-normal opacity-55" style={{ transform: isActive ? 'rotate(45deg)' : undefined, transition: 'transform 0.3s', display: 'inline-block' }}>
                      &#8599;
                    </b>
                  </button>
                )
              })}
            </div>
          </div>

          <div
            className="flex flex-wrap items-center gap-9 p-9"
            style={{ background: 'var(--panel-solid)', border: 'var(--brd-w) solid var(--brd)', minHeight: 260 }}
            aria-live="polite"
          >
            <span
              className="font-extrabold"
              style={{ fontSize: 110, lineHeight: 1, letterSpacing: '-0.05em', color: 'var(--accent)' }}
            >
              {stage.index}
            </span>
            <div>
              <span className="mb-2 block text-[11px] tracking-[0.05em] opacity-55">{stage.label}</span>
              <h3 className="whitespace-pre-line font-medium" style={{ fontSize: 26, lineHeight: 1.2, letterSpacing: '-0.015em' }}>
                {stage.display}
              </h3>
            </div>
            <div className="ml-auto grid min-w-[200px] gap-2 text-[13px]">
              {stage.example.map((line) => (
                <span key={line} className="py-[5px] opacity-65" style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}>
                  {line}
                </span>
              ))}
              <strong className="pt-1 font-medium" style={{ color: 'var(--accent)' }}>{stage.exampleLabel}</strong>
            </div>
          </div>
        </div>
      </section>

      {/* ── Manifesto ─────────────────────────────────────────────────── */}
      <section
        className="relative isolate flex flex-wrap items-center justify-between gap-8 overflow-hidden px-[clamp(22px,4.5vw,64px)] pb-[100px] pt-[70px]"
        style={{ background: 'var(--accent)', color: 'var(--on-accent)' }}
      >
        <div className="relative z-10 max-w-[640px]">
          <span className="text-[11px] font-extrabold uppercase tracking-[0.1em] opacity-80">
            FOR THE WORK THAT NEEDS AN ANSWER.
          </span>
          <h2 className="my-7 font-semibold" style={{ fontSize: 'clamp(32px,4.4vw,64px)', lineHeight: 1.1, letterSpacing: '-0.02em' }}>
            Less &ldquo;where was that?&rdquo;<br />
            More <em className="not-italic" style={{ fontFamily: 'Georgia, serif', fontWeight: 400 }}>&ldquo;here&rsquo;s why.&rdquo;</em>
          </h2>
          <p className="mb-8 max-w-[56ch] text-[15px] leading-[1.8] opacity-90">
            For the finance review, the research project, the next big decision. A workspace that
            keeps your answers close to their evidence.
          </p>
          <Link href="/signin">
            <Button variant="solid" style={{ background: 'var(--on-accent)', color: 'var(--accent)' }}>
              Make room for better thinking &#8599;
            </Button>
          </Link>
        </div>

        <div className="relative z-10 hidden items-center gap-5 lg:flex" style={{ fontSize: 60 }} aria-hidden>
          <span className="opacity-80">[</span>
          <div className="landing-rotating-word" style={{ width: 200, fontSize: 34, letterSpacing: '-0.02em' }}>
            <b>Sources.</b>
            <b>Answers.</b>
            <b>Clarity.</b>
          </div>
          <span className="opacity-80">]</span>
        </div>

        <span
          className="pointer-events-none absolute -bottom-[90px] -right-[10px] z-0 select-none font-extrabold"
          style={{ fontSize: 260, lineHeight: 1, letterSpacing: '-0.03em', color: 'rgba(255,255,255,0.08)' }}
          aria-hidden
        >
          cited.
        </span>
      </section>

      {/* ── Where your data goes (condensed trust section) ─────────────── */}
      <section className="mx-auto max-w-[1400px] px-[clamp(22px,4.5vw,64px)] py-16">
        <div className="grid gap-10 lg:grid-cols-[1.1fr_1fr]">
          <div>
            <span className="mb-4 block text-[11px] font-extrabold uppercase tracking-[0.1em]" style={{ color: 'var(--accent)' }}>
              WHERE YOUR DATA GOES
            </span>
            <p className="max-w-[38ch] font-extrabold" style={{ fontSize: 'clamp(22px,2.6vw,32px)', lineHeight: 1.3, letterSpacing: '-0.02em' }}>
              Your account keeps its own documents and chat history; the default model runs
              through our Azure deployment.
            </p>
            <p className="mt-4 max-w-[56ch] text-[14px] leading-[1.7] opacity-65">
              Retrieval uses Qdrant Cloud and self-hosted bge-m3 embeddings. Generation uses
              Azure-hosted gpt-5-mini by default. If you provide an OpenAI key, it&rsquo;s sent per
              request and never stored on the backend.
            </p>
          </div>
          <div className="grid gap-[2px]" style={{ background: 'var(--brd)' }}>
            {TRUST_POINTS.map(([title, detail]) => (
              <div key={title} className="p-5" style={{ background: 'var(--panel-solid)' }}>
                <div className="mb-1 text-[14px] font-extrabold">{title}</div>
                <div className="text-[13px] leading-[1.6] opacity-60">{detail}</div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* ── FAQ ───────────────────────────────────────────────────────── */}
      <section id="faq" className="mx-auto max-w-[1400px] grid gap-12 px-[clamp(22px,4.5vw,64px)] py-16 lg:grid-cols-[1fr_1.25fr]">
        <div>
          <span className="mb-6 block text-[11px] font-extrabold uppercase tracking-[0.1em]" style={{ color: 'var(--accent)' }}>
            03 / A FEW GOOD QUESTIONS
          </span>
          <h2 className="font-semibold" style={{ fontSize: 'clamp(30px,3.4vw,46px)', lineHeight: 1.1, letterSpacing: '-0.02em' }}>
            Glad you asked.
          </h2>
          <p className="mt-6 text-[14px] leading-[1.7] opacity-60">The essentials, before you jump in.</p>
        </div>
        <div>
          {FAQS.map((item) => (
            <details key={item.q} className="group" style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}>
              <summary className="flex cursor-pointer list-none items-center justify-between gap-6 py-[20px] text-[16px] font-medium marker:content-none">
                {item.q}
                <ChevronDown size={20} aria-hidden className="shrink-0 opacity-55 transition-transform duration-200 group-open:rotate-180" />
              </summary>
              <p className="max-w-[64ch] pb-6 text-[14px] leading-[1.7] opacity-65">{item.a}</p>
            </details>
          ))}
          <div style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }} />
        </div>
      </section>

      {/* ── Closing ───────────────────────────────────────────────────── */}
      <section
        className="mx-auto flex max-w-[1400px] flex-wrap items-center justify-between gap-8 px-[clamp(22px,4.5vw,64px)] py-16"
        style={{ borderTop: '2px solid var(--ink)' }}
      >
        <div>
          <span className="text-[11px] font-extrabold uppercase tracking-[0.1em]" style={{ color: 'var(--accent)' }}>
            YOUR NEXT GOOD QUESTION STARTS HERE.
          </span>
          <h2 className="my-7 font-semibold" style={{ fontSize: 'clamp(36px,6vw,80px)', lineHeight: 1.08, letterSpacing: '-0.03em' }}>
            Bring your files.<br />
            <em className="not-italic" style={{ color: 'var(--accent)' }}>Find your clarity.</em>
          </h2>
          <Link href="/signin">
            <Button variant="cta" breathe>
              Get started with Citely &#8599;
            </Button>
          </Link>
        </div>
        <a
          href="/signin"
          aria-label="Get started with Citely"
          className="hidden text-[140px] leading-none opacity-90 transition-transform duration-500 hover:-translate-y-3 hover:translate-x-3 lg:block"
          style={{ color: 'var(--accent)' }}
        >
          &#8599;
        </a>
      </section>

      {/* ── Footer ────────────────────────────────────────────────────── */}
      <footer style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}>
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-6 px-[clamp(22px,4.5vw,64px)] py-7 text-[13px]">
          <a href={REPO_URL} target="_blank" rel="noreferrer" className="font-extrabold">
            Repository &#8594;
          </a>
          <span className="opacity-55">MIT licence</span>
          <span className="opacity-55">Vaibhav &middot; Semantic Q&amp;A over Large Documents</span>
          <Link href="/privacy" className="font-extrabold opacity-70 hover:opacity-100">
            Privacy Policy
          </Link>
          <div className="flex-1" />
          <Link href="/signin">
            <Button variant="ghost">Sign in &#8594;</Button>
          </Link>
        </div>
      </footer>
    </main>
  )
}
