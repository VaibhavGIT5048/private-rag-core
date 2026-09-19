'use client'

// The chat workspace. Ingest still lives here for a document's first upload
// (or adding another while chatting), but once a document is selected this
// becomes a WhatsApp-style two-pane layout: conversation (left) and sources
// (right) — ported from the Citely-Modernist studio.html/citely.css
// reference's `.desk-panes`/`.message` structure.
//
// Phase 1 deliberately ships TWO panes, not the reference's three: the
// center document-viewer pane and the right notes pane don't exist yet (no
// original-file storage, no notes/highlights backend — that's Phase 2). The
// existing, real citation-sources list takes the position the document
// viewer will eventually occupy, clearly labeled as such — not a fake
// preview standing in for one. No notes panel is rendered at all rather than
// showing an empty "coming soon" box in its place.

import { useCallback, useEffect, useState, useRef } from 'react'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown'

import { API_BASE_URL, STORAGE_KEYS } from '@/config'
import { useActivity } from '@/hooks/useActivity'
import { useRequireAuth } from '@/hooks/useAuth'
import { useHealth } from '@/hooks/useHealth'
import { useToast } from '@/hooks/useToast'
import { useUiPrefs } from '@/hooks/useUiPrefs'
import { formatApiError } from '@/lib/apiError'
import {
  CITE_SCHEME,
  formatScore,
  maxScore,
  matchSourceIndices,
  parseCitationHref,
  scoreBarPercent,
  toMarkdownWithCitationLinks,
} from '@/lib/citations'
import { MAX_PIPE_STAGE, QUERY_STAGES } from '@/lib/pipeline'
import { ApiError, getChatHistory, query } from '@/services/api'
import type { ChatTurnSummary, IngestResponse, SourceChunk } from '@/types/api'
import { IngestPanel } from '@/components/IngestPanel'
import { PipelineVisualiser } from '@/components/PipelineVisualiser'
import { Button, Mono, Panel, PanelHeader, Spinner } from '@/components/ui'

interface Turn {
  id: string
  question: string
  topK: number
  pending: boolean
  answer?: string
  sources: SourceChunk[]
  model?: string
  requestId?: string
  error?: string
  errorTitle?: string
  sourcesOpen?: boolean
}

interface CitationFocus {
  turnId: string
  source: string
  page: string
}

const DEFAULT_TOP_K = 4
// A reader who has scrolled further than this from the bottom is treated as
// "reading history" — a new answer shows the pill instead of yanking them
// down, matching the reference's exact near-bottom heuristic.
const NEAR_BOTTOM_PX = 96

function historyTurn(turn: ChatTurnSummary): Turn {
  return {
    id: turn.id,
    question: turn.question,
    topK: DEFAULT_TOP_K,
    pending: false,
    answer: turn.answer,
    sources: turn.sources ?? [],
  }
}

function formatTime(value?: string): string {
  if (!value) return ''
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return ''
  return parsed.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

export function ChatWorkspaceView() {
  const router = useRouter()
  const params = useSearchParams()
  const { ready } = useRequireAuth()
  const documentId = params.get('doc')
  const { health, isConnected, waking } = useHealth()
  const { setBusy } = useActivity()
  const { flash, announce } = useToast()
  const { motionOff } = useUiPrefs()

  const [question, setQuestion] = useState('')
  const [topK, setTopK] = useState(DEFAULT_TOP_K)
  const [optionsOpen, setOptionsOpen] = useState(false)
  const [transcript, setTranscript] = useState<Turn[]>([])
  const [querying, setQuerying] = useState(false)
  const [thinkingIdx, setThinkingIdx] = useState(0)
  const [typed, setTyped] = useState(0)
  const [pipeStage, setPipeStage] = useState(-1)
  const [typingTurnId, setTypingTurnId] = useState<string | null>(null)
  // Which turn's sources the right pane shows. null means "the newest",
  // rather than pinning an id, so a fresh answer takes over automatically.
  const [selectedTurnId, setSelectedTurnId] = useState<string | null>(null)
  const [focus, setFocus] = useState<CitationFocus | null>(null)
  const [byoKey, setByoKey] = useState('')
  const [historyLoading, setHistoryLoading] = useState(false)
  const [historyError, setHistoryError] = useState<string | null>(null)
  const [unread, setUnread] = useState(false)

  const messagesRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    try {
      const stored = localStorage.getItem(STORAGE_KEYS.byoOpenAiKey)
      if (stored) setByoKey(stored)
    } catch {
      /* private browsing — falls back to session-only, unpersisted */
    }
  }, [])

  const updateByoKey = useCallback((value: string) => {
    setByoKey(value)
    try {
      if (value) localStorage.setItem(STORAGE_KEYS.byoOpenAiKey, value)
      else localStorage.removeItem(STORAGE_KEYS.byoOpenAiKey)
    } catch {
      /* ignore */
    }
  }, [])

  const stageTimer = useRef<ReturnType<typeof setInterval> | null>(null)
  const typeTimer = useRef<ReturnType<typeof setInterval> | null>(null)

  const clearTimers = useCallback(() => {
    if (stageTimer.current) clearInterval(stageTimer.current)
    if (typeTimer.current) clearInterval(typeTimer.current)
    stageTimer.current = null
    typeTimer.current = null
  }, [])

  useEffect(() => () => clearTimers(), [clearTimers])

  // A workbench without a document is still useful for the first upload, but
  // a resumed workbench must load the saved conversation before accepting a
  // new question.
  useEffect(() => {
    if (!ready || !documentId) {
      if (ready && !documentId) setTranscript([])
      return
    }
    const controller = new AbortController()
    setHistoryLoading(true)
    setHistoryError(null)
    void getChatHistory(documentId, controller.signal)
      .then((turns) => {
        setTranscript(turns.map(historyTurn))
      })
      .catch((err) => {
        if (controller.signal.aborted) return
        setHistoryError(formatApiError(err, 'Could not load chat history.'))
      })
      .finally(() => {
        if (!controller.signal.aborted) setHistoryLoading(false)
      })
    return () => controller.abort()
  }, [documentId, ready])

  // Land at the bottom once history first loads, so a resumed conversation
  // opens on its most recent turn rather than its first.
  useEffect(() => {
    if (historyLoading) return
    const el = messagesRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [historyLoading])

  const isNearBottom = useCallback(() => {
    const el = messagesRef.current
    if (!el) return true
    return el.scrollHeight - el.scrollTop - el.clientHeight < NEAR_BOTTOM_PX
  }, [])

  const scrollToBottom = useCallback(() => {
    const el = messagesRef.current
    if (!el) return
    el.scrollTop = el.scrollHeight
    setUnread(false)
  }, [])

  const onMessagesScroll = useCallback(() => {
    if (isNearBottom()) setUnread(false)
  }, [isNearBottom])

  const startTyping = useCallback(
    (turnId: string, answer: string) => {
      if (motionOff) {
        setTypingTurnId(null)
        setTyped(answer.length)
        return
      }

      if (typeTimer.current) clearInterval(typeTimer.current)
      setTyped(0)
      setTypingTurnId(turnId)
      const step = Math.max(2, Math.round(answer.length / 90))
      typeTimer.current = setInterval(() => {
        setTyped((current) => {
          const next = current + step
          if (next >= answer.length) {
            if (typeTimer.current) clearInterval(typeTimer.current)
            typeTimer.current = null
            setTypingTurnId(null)
            return answer.length
          }
          return next
        })
      }, 26)
    },
    [motionOff],
  )

  const patchTurn = useCallback((id: string, patch: Partial<Turn>) => {
    setTranscript((current) => current.map((turn) => (turn.id === id ? { ...turn, ...patch } : turn)))
  }, [])

  const focusCitation = useCallback(
    (turnId: string, source: string, page: string) => {
      const alreadyFocused =
        focus?.turnId === turnId && focus.source === source && focus.page === page
      setFocus(alreadyFocused ? null : { turnId, source, page })
      if (!alreadyFocused) {
        setSelectedTurnId(turnId)
        patchTurn(turnId, { sourcesOpen: true })
      }
    },
    [focus, patchTurn],
  )

  const submitQuery = useCallback(async () => {
    const trimmed = question.trim()
    if (!trimmed || querying || !isConnected) return

    const id = `q-${Date.now()}`
    const wasNearBottom = isNearBottom()
    setTranscript((current) => current.concat([{ id, question: trimmed, topK, pending: true, sources: [] }]))
    setQuestion('')
    setQuerying(true)
    setThinkingIdx(0)
    setTyped(0)
    setTypingTurnId(null)
    setSelectedTurnId(null)
    setPipeStage(0)
    setFocus(null)
    setBusy('querying')
    clearTimers()
    if (wasNearBottom) requestAnimationFrame(scrollToBottom)
    else setUnread(true)

    stageTimer.current = setInterval(() => {
      setThinkingIdx((current) => (current + 1) % QUERY_STAGES.length)
      setPipeStage((current) => Math.min(current + 1, MAX_PIPE_STAGE))
    }, 620)

    try {
      if (!documentId) {
        setTranscript((current) => current.filter((turn) => turn.id !== id))
        flash('Ingest a document first, then ask a question.')
        return
      }
      const result = await query(documentId, trimmed, topK, byoKey || undefined)
      const sources = result.sources ?? []
      patchTurn(id, {
        pending: false,
        answer: result.answer,
        sources,
        model: result.model,
        requestId: result.request_id,
      })
      setPipeStage(MAX_PIPE_STAGE)
      announce(`Answer ready with ${sources.length} sources.`)
      startTyping(id, result.answer)
      if (isNearBottom()) requestAnimationFrame(scrollToBottom)
      else setUnread(true)
    } catch (err) {
      const apiErr = err instanceof ApiError ? err : null
      const notIngested = apiErr?.isNotIngested ?? false
      const detail =
        notIngested
          ? 'Nothing is indexed yet, so there is nothing to ground an answer in. Ingest a document and ask again.'
          : apiErr?.detail ?? (err instanceof Error ? err.message : 'Unknown error')
      patchTurn(id, {
        pending: false,
        error: detail,
        errorTitle: notIngested
          ? 'No document indexed yet'
          : `Request failed${apiErr?.status ? ` — HTTP ${apiErr.status}` : ''}`,
        requestId: apiErr?.requestId ?? 'none returned',
      })
      flash(notIngested ? 'Ingest a document first' : `Query failed — ${detail}`)
    } finally {
      if (stageTimer.current) clearInterval(stageTimer.current)
      stageTimer.current = null
      setQuerying(false)
      setBusy(null)
    }
  }, [announce, byoKey, clearTimers, documentId, flash, isConnected, isNearBottom, patchTurn, question, querying, scrollToBottom, setBusy, startTyping, topK])

  const connected = isConnected
  const hasExistingIndex = Boolean(documentId)
  const latestTurn = transcript.at(-1) ?? null
  const selectedTurn = transcript.find((turn) => turn.id === selectedTurnId) ?? latestTurn

  const renderAnswer = (turn: Turn) => {
    const full = turn.answer ?? ''
    const stillTyping = turn.id === typingTurnId && Boolean(full) && typed < full.length
    const visibleAnswer = stillTyping ? full.slice(0, typed) : full

    return (
      <div
        className="answer-prose max-w-none text-[14px] leading-[1.75]"
        data-typing={stillTyping ? 'true' : 'false'}
      >
        <ReactMarkdown
          urlTransform={(url) => (url.startsWith(CITE_SCHEME) ? url : defaultUrlTransform(url))}
          components={{
            a: ({ href, children, node, ...props }) => {
              const cite = href ? parseCitationHref(href) : null
              if (!cite) {
                return (
                  <a href={href} target="_blank" rel="noopener noreferrer" {...props}>
                    {children}
                  </a>
                )
              }
              const active =
                focus?.turnId === turn.id && focus.source === cite.source && focus.page === cite.page
              return (
                <button
                  type="button"
                  data-citation=""
                  aria-pressed={active}
                  onClick={() => focusCitation(turn.id, cite.source, cite.page)}
                  className="mx-[3px] inline-flex items-center rounded-[var(--r-sm)] border px-2 py-[2px] text-[12px] font-extrabold transition-transform"
                  style={{
                    verticalAlign: '1px',
                    borderColor: 'var(--accent)',
                    background: active ? 'var(--accent)' : 'var(--tint)',
                    color: active ? 'var(--on-accent)' : 'var(--accent-hi)',
                  }}
                >
                  {cite.source} · p{cite.page}
                </button>
              )
            },
          }}
        >
          {toMarkdownWithCitationLinks(visibleAnswer)}
        </ReactMarkdown>
      </div>
    )
  }

  // One turn = two bubbles: the question (user, right-aligned) and the
  // answer/error/pending state (assistant, left-aligned) — WhatsApp-style,
  // ported from the reference's `.message.own`/`.message.assistant` pattern.
  const renderTurnBubbles = (turn: Turn) => {
    const isSelected = turn.id === selectedTurn?.id
    return (
      <div key={turn.id} className="grid gap-2">
        <div
          className="chat-bubble ml-auto max-w-[85%] px-4 py-3"
          style={{ background: 'var(--tint)', borderRadius: 'var(--r-sm) 2px var(--r-sm) var(--r-sm)' }}
        >
          <div className="mb-1 flex items-center justify-between gap-4 text-[11px] opacity-55">
            <strong className="font-extrabold">You</strong>
          </div>
          <div className="text-[14px] leading-[1.6]">{turn.question}</div>
        </div>

        <button
          type="button"
          onClick={() => setSelectedTurnId(turn.id)}
          className="chat-bubble mr-auto max-w-[92%] px-4 py-3 text-left"
          style={{
            background: 'var(--panel-solid)',
            border: `var(--brd-w) solid ${isSelected ? 'var(--accent)' : 'var(--brd)'}`,
            borderRadius: '2px var(--r-sm) var(--r-sm) var(--r-sm)',
          }}
        >
          <div className="mb-2 flex items-center justify-between gap-4 text-[11px] opacity-55">
            <strong className="flex items-center gap-[6px] font-extrabold">
              <span
                className="flex h-[18px] w-[18px] items-center justify-center text-[10px]"
                style={{ background: 'var(--accent)', color: 'var(--on-accent)', borderRadius: 4 }}
              >
                C
              </span>
              Citely
            </strong>
          </div>

          {turn.pending && (
            <div className="flex items-center gap-3 text-[13px] opacity-70">
              <Spinner size={14} />
              <span>{QUERY_STAGES[thinkingIdx]}</span>
            </div>
          )}

          {turn.error && (
            <div role="alert" className="grid gap-2 text-[13px] leading-[1.5]">
              <div className="font-extrabold">{turn.errorTitle ?? 'Request failed'}</div>
              <div className="opacity-75">{turn.error}</div>
            </div>
          )}

          {turn.answer && !turn.error && renderAnswer(turn)}

          {turn.sources.length > 0 && (
            <div className="mt-3 flex items-center gap-2 text-[11px] font-extrabold uppercase tracking-[0.08em]" style={{ color: isSelected ? 'var(--accent)' : undefined, opacity: isSelected ? 1 : 0.5 }}>
              {turn.sources.length} source{turn.sources.length === 1 ? '' : 's'} &rarr; see panel
            </div>
          )}
        </button>
      </div>
    )
  }

  const renderSourcesPane = (turn: Turn | null) => {
    if (!turn) {
      return (
        <div className="p-6 text-[13px] leading-[1.6] opacity-55">
          Ask a question and its sources will appear here.
        </div>
      )
    }
    const sourceMax = maxScore(turn.sources)
    const focusedIndices =
      focus?.turnId === turn.id ? matchSourceIndices(turn.sources, focus.source, focus.page) : []

    if (turn.sources.length === 0) {
      return (
        <div className="p-6 text-[13px] opacity-55">
          {turn.pending ? 'Retrieving…' : 'No sources returned for this answer.'}
        </div>
      )
    }

    return (
      <div className="grid gap-3 p-4">
        {turn.sources.map((source, index) => {
          const focused = focusedIndices.includes(index)
          return (
            <button
              key={`${turn.id}-${index}`}
              type="button"
              onClick={() =>
                setFocus((current) =>
                  current?.turnId === turn.id && current.source === source.source && current.page === String(source.page ?? '—')
                    ? null
                    : { turnId: turn.id, source: source.source, page: String(source.page ?? '—') },
                )
              }
              className="grid gap-3 text-left transition-transform"
              style={{
                padding: '14px',
                background: focused ? 'var(--tint)' : 'var(--panel-solid)',
                border: `var(--brd-w) solid ${focused ? 'var(--accent)' : 'var(--brd)'}`,
              }}
            >
              <div className="flex flex-wrap items-baseline justify-between gap-3">
                <div className="text-[13px] font-extrabold">{source.source}</div>
                <div className="flex flex-wrap gap-2 text-[10.5px] font-extrabold uppercase tracking-[0.06em] opacity-55">
                  <span>{source.page ?? 'page —'}</span>
                  <span>score {formatScore(source.score)}</span>
                </div>
              </div>
              <div className="h-[5px] overflow-hidden" style={{ background: 'var(--brd)' }}>
                <span
                  style={{ width: scoreBarPercent(source.score, sourceMax), background: 'var(--accent)', transition: 'width .9s cubic-bezier(.2,.8,.2,1)' }}
                  className="block h-full"
                />
              </div>
              <div className="text-[12.5px] leading-[1.55] opacity-75">{source.content || 'No excerpt returned.'}</div>
            </button>
          )
        })}
      </div>
    )
  }

  const onIngested = (stats: IngestResponse) => {
    router.replace(`/workbench?doc=${encodeURIComponent(stats.document_id)}`)
  }

  if (!ready) {
    return (
      <main className="mx-auto w-full max-w-[1100px] px-6 py-24">
        <Spinner size={18} />
      </main>
    )
  }

  // No document selected: the ingest flow, full width — there is nothing to
  // chat about yet, so the two-pane chat layout below doesn't apply here.
  if (!documentId) {
    return (
      <main className="mx-auto max-w-[900px] px-6 pb-20 pt-10">
        <div className="mb-6">
          <span className="mb-2 block text-[10px] font-extrabold uppercase tracking-[0.12em]" style={{ color: 'var(--accent)' }}>
            NEW CONVERSATION
          </span>
          <h1 className="font-extrabold" style={{ fontSize: 'clamp(24px,2.4vw,32px)', lineHeight: 1.05, letterSpacing: '-0.03em' }}>
            Ingest a document to start asking questions.
          </h1>
        </div>

        {!connected && (
          <Panel className="mb-6">
            <div className="p-5">
              <div className="mb-2 flex items-center gap-2 text-[11px] font-extrabold uppercase tracking-[0.12em] opacity-55">
                {waking && <Spinner size={12} />}
                {waking ? 'Waking the backend' : 'Backend unavailable'}
              </div>
              <div className="text-[14px] leading-[1.55] opacity-75">
                {waking ? (
                  <>It scales to zero when idle, so the first visit after a quiet spell takes about half a minute to start. This page connects itself the moment it is ready.</>
                ) : (
                  <>Still no response from <span className="font-extrabold">{API_BASE_URL}</span>. This activates automatically once /health reports ok.</>
                )}
              </div>
              {!waking && (
                <div className="mt-4">
                  <Link href="/home">
                    <Button variant="ghost">Back to home</Button>
                  </Link>
                </div>
              )}
            </div>
          </Panel>
        )}

        <IngestPanel connected={connected} hasExistingIndex={hasExistingIndex} onIngested={onIngested} />
      </main>
    )
  }

  // Document selected: the real two-pane chat workspace.
  return (
    <main className="mx-auto max-w-[1400px] px-[18px] pb-14 pt-5">
      <div className="mb-4 flex flex-wrap items-center gap-4" style={{ borderBottom: 'var(--brd-w) solid var(--brd)', paddingBottom: 14 }}>
        <Link href="/home" className="flex shrink-0 items-center gap-2 text-[12px] font-extrabold opacity-75 hover:opacity-100" style={{ borderRight: 'var(--brd-w) solid var(--brd)', paddingRight: 16 }}>
          &larr; Back to Home
        </Link>
        <div className="min-w-0 flex-1">
          <div className="truncate font-mono text-[12px] opacity-60" title={documentId}>{documentId}</div>
        </div>
        <span className="flex shrink-0 items-center gap-[6px] text-[12px] font-extrabold">
          <span className="h-2 w-2 rounded-full" aria-hidden style={{ background: connected ? 'var(--accent)' : 'var(--brd)' }} />
          {connected ? 'Connected' : 'Offline'}
        </span>
        <Button variant="ghost" onClick={() => router.push('/workbench')}>
          + New document
        </Button>
      </div>

      {!connected && (
        <Panel className="mb-4">
          <div className="p-4 text-[13px] leading-[1.5] opacity-75">
            {waking ? 'Waking the backend — this reconnects automatically.' : `Still no response from ${API_BASE_URL}.`}
          </div>
        </Panel>
      )}

      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        {/* Conversation pane */}
        <div className="flex min-w-0 flex-col" style={{ border: 'var(--brd-w) solid var(--brd)', background: 'var(--panel-solid)' }}>
          <div className="flex items-center justify-between gap-3 px-5 py-4" style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}>
            <div>
              <span className="block text-[10px] font-extrabold uppercase tracking-[0.1em] opacity-55">01 / CONVERSATION</span>
              <h2 className="mt-1 text-[15px] font-semibold">Ask this document</h2>
            </div>
          </div>

          <div className="relative flex-1" style={{ background: 'var(--bg)' }}>
            <div
              ref={messagesRef}
              onScroll={onMessagesScroll}
              className="chat-message-region max-h-[62vh] min-h-[360px] overflow-y-auto px-5 py-5"
            >
              {historyError && (
                <div role="alert" className="mb-4 p-3 text-[13px]" style={{ border: 'var(--brd-w) solid var(--accent)' }}>
                  {historyError}
                </div>
              )}
              {historyLoading ? (
                <div className="flex items-center gap-3 p-6 text-[13px] opacity-70">
                  <Spinner size={16} /> Loading saved conversation…
                </div>
              ) : transcript.length === 0 ? (
                <div className="grid gap-2 p-6">
                  <div className="text-[16px] font-extrabold tracking-[-0.02em]">Ask something specific.</div>
                  <div className="max-w-[46ch] text-[13px] leading-[1.55] opacity-65">
                    Questions are answered only from this document. Anything it cannot support, it
                    will say so rather than invent.
                  </div>
                </div>
              ) : (
                <div className="grid gap-5">{transcript.map(renderTurnBubbles)}</div>
              )}
            </div>

            {unread && (
              <button
                type="button"
                onClick={scrollToBottom}
                className="absolute bottom-4 left-1/2 -translate-x-1/2 px-4 py-2 text-[12px] font-extrabold"
                style={{ background: 'var(--ink)', color: 'var(--bg)', borderRadius: 999, boxShadow: 'var(--shadow)' }}
              >
                &#8595; New message
              </button>
            )}
          </div>

          {/* Composer — fixed footer of the pane, outside the scrollable list. */}
          <div className="shrink-0 px-4 py-3" style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}>
            <button
              type="button"
              onClick={() => setOptionsOpen((v) => !v)}
              className="mb-2 text-[11px] font-extrabold uppercase tracking-[0.08em] opacity-55 hover:opacity-85"
            >
              {optionsOpen ? 'Hide options' : 'Options (top-k, your own OpenAI key)'}
            </button>
            {optionsOpen && (
              <div className="mb-3 grid gap-3 p-3" style={{ background: 'var(--chip-bg)', border: 'var(--brd-w) solid var(--brd)' }}>
                <div className="flex flex-wrap items-center gap-2">
                  <label htmlFor="top-k" className="text-[11px] font-extrabold uppercase tracking-[0.1em] opacity-55">top-k</label>
                  <select
                    id="top-k"
                    value={topK}
                    onChange={(e) => setTopK(Math.max(1, Math.min(20, Number(e.target.value) || 1)))}
                    className="px-[7px] py-[5px] text-[12px] font-extrabold"
                    style={{ color: 'var(--ink)', background: 'var(--panel-solid)', border: 'var(--brd-w) solid var(--brd)' }}
                  >
                    {[3, 4, 5, 6, 8, 10].map((value) => (
                      <option key={value} value={value}>{value}</option>
                    ))}
                  </select>
                </div>
                <div>
                  <label htmlFor="byo-openai-key" className="mb-1 block text-[11px] font-extrabold uppercase tracking-[0.1em] opacity-55">
                    Your OpenAI key (optional)
                  </label>
                  <input
                    id="byo-openai-key"
                    type="password"
                    autoComplete="off"
                    value={byoKey}
                    onChange={(e) => updateByoKey(e.target.value)}
                    placeholder="sk-… uses your own OpenAI billing for this answer"
                    className="w-full px-[10px] py-[6px] text-[12.5px]"
                    style={{ color: 'var(--ink)', background: 'var(--panel-solid)', border: 'var(--brd-w) solid var(--brd)' }}
                  />
                  <p className="mt-1 text-[11px] opacity-55">Stored only in this browser, sent with this request, never saved on the backend.</p>
                </div>
              </div>
            )}

            <div style={{ border: 'var(--brd-w) solid var(--brd)', background: 'var(--panel-solid)' }} className="p-[10px]">
              <textarea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey) {
                    e.preventDefault()
                    void submitQuery()
                  }
                }}
                placeholder="Ask a question about this document…"
                rows={2}
                className="w-full resize-none bg-transparent text-[14px] leading-[1.5] outline-none"
                style={{ color: 'var(--ink)' }}
              />
              <div className="mt-2 flex items-center justify-between">
                <span className="text-[11px] opacity-55">
                  {querying ? QUERY_STAGES[thinkingIdx] : 'Enter to send · Shift+Enter for a new line'}
                </span>
                <button
                  type="button"
                  aria-label="Send message"
                  onClick={() => void submitQuery()}
                  disabled={!question.trim() || querying || !connected}
                  className="flex h-8 w-8 items-center justify-center disabled:opacity-40"
                  style={{ background: 'var(--accent)', color: 'var(--on-accent)' }}
                >
                  {querying ? <Spinner size={13} /> : '↑'}
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* Sources pane — the honest placeholder for a future document
            viewer: it's the existing, real citation-sources list, not a
            fabricated preview. */}
        <div className="min-w-0" style={{ border: 'var(--brd-w) solid var(--brd)', background: 'var(--panel-solid)' }}>
          <div className="flex items-center justify-between gap-3 px-5 py-4" style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}>
            <div>
              <span className="block text-[10px] font-extrabold uppercase tracking-[0.1em] opacity-55">02 / SOURCES</span>
              <h2 className="mt-1 text-[15px] font-semibold">
                {selectedTurn ? `${selectedTurn.sources.length} source${selectedTurn.sources.length === 1 ? '' : 's'}` : 'Sources'}
              </h2>
            </div>
          </div>
          <div className="max-h-[62vh] overflow-y-auto">{renderSourcesPane(selectedTurn)}</div>
          <div className="px-5 py-3 text-[11px] opacity-45" style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}>
            Document preview is coming in a later phase — this panel will let you view the page a
            citation points to directly.
          </div>
        </div>
      </div>

      {/* Pipeline is reference material, not part of the ask-and-read loop —
          full width underneath. */}
      <div className="mt-7">
        <Panel>
          <PanelHeader
            title="Pipeline"
            right={<span className="text-[11px] font-extrabold uppercase tracking-[0.1em] opacity-50">illustrative</span>}
          />
          <div className="overflow-x-auto p-6">
            <div className="min-w-[720px] max-w-[940px]">
              <PipelineVisualiser stage={pipeStage} />
            </div>
          </div>
        </Panel>
      </div>
    </main>
  )
}
