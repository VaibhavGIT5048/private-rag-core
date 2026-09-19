'use client'

// Every document this account has ingested. Resuming one carries its chat
// history with it, which is the point: before multi-document support, a second
// upload destroyed the first and there was nothing to come back to.
//
// File-manager visuals ported from the Citely-Modernist studio.html/citely.css
// reference (finder toolbar, file-symbol icons, list/grid toggle). Multi-select,
// folders, and breadcrumb back/forward are deliberately NOT added here — there
// is no folder data model yet (arrives with workspaces in a later phase), and
// building those affordances now with nothing behind them would be exactly the
// kind of fake-looking control this pass is meant to avoid.

import { useCallback, useEffect, useMemo, useState } from 'react'
import { useRouter } from 'next/navigation'
import { FileText, Folder, LayoutGrid, List, Plus, Search, Trash2 } from 'lucide-react'

import { useAuth, useRequireAuth } from '@/hooks/useAuth'
import { useToast } from '@/hooks/useToast'
import { formatApiError } from '@/lib/apiError'
import { deleteDocument, listDocuments } from '@/services/api'
import type { DocumentSummary } from '@/types/api'
import { Button, Mono, Spinner } from '@/components/ui'

type FileView = 'list' | 'grid'

function formatDate(value: string): string {
  const parsed = new Date(value)
  if (Number.isNaN(parsed.getTime())) return value
  return parsed.toLocaleString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit',
  })
}

const symbolStyle = {
  border: 'var(--brd-w) solid var(--brd)',
  background: 'var(--chip-bg)',
  color: 'var(--ink)',
} as const

export function HomeView() {
  const { ready } = useRequireAuth()
  const { user } = useAuth()
  const { flash } = useToast()
  const router = useRouter()

  const [documents, setDocuments] = useState<DocumentSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [deleting, setDeleting] = useState<string | null>(null)
  // Session-only, matching the reference (it doesn't persist this choice
  // across reloads either) — not worth a new localStorage key for.
  const [view, setView] = useState<FileView>('list')
  const [query, setQuery] = useState('')

  // Warmup now fires once app-wide from HealthProvider, which happens earlier
  // than reaching this page — so there is deliberately no call here.

  const refresh = useCallback(async (signal?: AbortSignal) => {
    try {
      setDocuments(await listDocuments(signal))
      setError(null)
    } catch (err) {
      if (signal?.aborted) return
      setError(formatApiError(err, 'Could not load your documents.'))
    }
  }, [])

  useEffect(() => {
    if (!ready) return
    const controller = new AbortController()
    void refresh(controller.signal)
    return () => controller.abort()
  }, [ready, refresh])

  const remove = useCallback(
    async (doc: DocumentSummary) => {
      if (!window.confirm(`Delete "${doc.filename}"? Its chat history goes too. This cannot be undone.`)) {
        return
      }
      setDeleting(doc.id)
      try {
        await deleteDocument(doc.id)
        setDocuments((current) => (current ?? []).filter((d) => d.id !== doc.id))
        flash('Document deleted.')
      } catch (err) {
        flash(formatApiError(err, 'Delete failed.'))
      } finally {
        setDeleting(null)
      }
    },
    [flash],
  )

  const visible = useMemo(() => {
    if (!documents) return null
    const q = query.trim().toLowerCase()
    if (!q) return documents
    return documents.filter((d) => d.filename.toLowerCase().includes(q))
  }, [documents, query])

  if (!ready) {
    return (
      <main className="mx-auto w-full max-w-[1100px] px-6 py-24">
        <Spinner size={18} />
      </main>
    )
  }

  return (
    <main className="mx-auto w-full max-w-[1100px] px-6 py-14">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <span className="text-[10px] font-extrabold uppercase tracking-[0.12em]" style={{ color: 'var(--accent)' }}>
            THE KNOWLEDGE INDEX
          </span>
          <h1
            className="mt-3 text-[38px] font-extrabold leading-[1.05] tracking-[-0.03em]"
            style={{ color: 'var(--ink)' }}
          >
            Pick up where you left off.
          </h1>
          {user && <p className="mt-2 text-[13px] opacity-60">Signed in as {user.email}</p>}
        </div>
        <Button variant="solid" onClick={() => router.push('/workbench')}>
          <Plus size={14} aria-hidden />
          Ingest a document
        </Button>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-6 px-[14px] py-[12px] text-[13px]"
          style={{ background: 'var(--chip-bg)', border: 'var(--brd-w) solid var(--accent)', borderRadius: 'var(--r-sm)' }}
        >
          {error}
        </div>
      )}

      <div className="mt-8 flex flex-col" style={{ border: 'var(--brd-w) solid var(--brd)' }}>
        {/* Finder toolbar: "All files" breadcrumb (no back/forward — nothing
            to navigate without folders yet) + search + list/grid toggle. */}
        <div
          className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
          style={{ borderBottom: 'var(--brd-w) solid var(--brd)' }}
        >
          <div className="flex min-w-0 items-center gap-2 text-[13px] opacity-70">
            <Folder size={15} aria-hidden />
            All files
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <label
              className="flex items-center gap-2 px-[10px] py-[7px]"
              style={{ border: 'var(--brd-w) solid var(--brd)', background: 'var(--chip-bg)' }}
            >
              <Search size={14} aria-hidden className="opacity-55" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Find a file…"
                aria-label="Search files"
                className="w-[170px] bg-transparent text-[13px] outline-none"
                style={{ color: 'var(--ink)' }}
              />
            </label>
            <div className="flex" style={{ border: 'var(--brd-w) solid var(--brd)' }}>
              <button
                type="button"
                onClick={() => setView('list')}
                aria-label="List view"
                aria-pressed={view === 'list'}
                className="flex h-9 w-9 items-center justify-center"
                style={{ background: view === 'list' ? 'var(--ink)' : 'transparent', color: view === 'list' ? 'var(--bg)' : 'var(--ink)' }}
              >
                <List size={17} aria-hidden />
              </button>
              <button
                type="button"
                onClick={() => setView('grid')}
                aria-label="Grid view"
                aria-pressed={view === 'grid'}
                className="flex h-9 w-9 items-center justify-center"
                style={{ background: view === 'grid' ? 'var(--ink)' : 'transparent', color: view === 'grid' ? 'var(--bg)' : 'var(--ink)' }}
              >
                <LayoutGrid size={17} aria-hidden />
              </button>
            </div>
          </div>
        </div>

        {/* Independent scroll — the toolbar/header above and the footer below
            stay fixed while a long list scrolls inside this region only. */}
        <div className="max-h-[560px] overflow-y-auto">
          {visible === null ? (
            <div className="flex items-center gap-3 p-6 text-[14px] opacity-70">
              <Spinner size={15} /> Loading…
            </div>
          ) : visible.length === 0 ? (
            <div className="grid gap-3 p-6">
              <p className="text-[15px] leading-[1.6]">
                {query
                  ? 'No matching files.'
                  : 'Nothing ingested yet. Upload a document and it will appear here, with its chat history, ready to resume any time.'}
              </p>
              {!query && (
                <div>
                  <Button variant="solid" onClick={() => router.push('/workbench')}>
                    <Plus size={14} aria-hidden />
                    Ingest your first document
                  </Button>
                </div>
              )}
            </div>
          ) : view === 'list' ? (
            <ul>
              {visible.map((doc) => (
                <li
                  key={doc.id}
                  className="flex flex-wrap items-center justify-between gap-4 px-5 py-4"
                  style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}
                >
                  <div className="flex min-w-0 items-start gap-3">
                    <span className="flex h-11 w-11 shrink-0 items-center justify-center" style={symbolStyle}>
                      <FileText size={22} aria-hidden className="opacity-70" />
                    </span>
                    <div className="min-w-0">
                      <div className="truncate text-[16px] font-extrabold">{doc.filename}</div>
                      <div className="mt-[3px] text-[12px] opacity-60">
                        {formatDate(doc.ingested_at)}
                        {doc.pages ? ` · ${doc.pages} pages` : ''}
                        {doc.indexed_chunks ? ` · ${doc.indexed_chunks} chunks indexed` : ''}
                      </div>
                      <Mono className="mt-[3px] block text-[10.5px] opacity-40">{doc.id}</Mono>
                    </div>
                  </div>

                  <div className="flex shrink-0 items-center gap-2">
                    <Button variant="solid" onClick={() => router.push(`/workbench?doc=${encodeURIComponent(doc.id)}`)}>
                      Resume
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => void remove(doc)}
                      disabled={deleting === doc.id}
                      aria-label={`Delete ${doc.filename}`}
                    >
                      {deleting === doc.id ? <Spinner size={13} /> : <Trash2 size={14} aria-hidden />}
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          ) : (
            <div className="grid grid-cols-1 gap-4 p-4 sm:grid-cols-2 lg:grid-cols-3">
              {visible.map((doc) => (
                <div
                  key={doc.id}
                  className="flex min-h-[175px] flex-col gap-3 p-4"
                  style={{ border: 'var(--brd-w) solid var(--brd)' }}
                >
                  <span className="flex h-11 w-11 items-center justify-center" style={symbolStyle}>
                    <FileText size={22} aria-hidden className="opacity-70" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[16px] font-extrabold leading-[1.3]">{doc.filename}</div>
                    <div className="mt-[4px] text-[11px] opacity-60">
                      {formatDate(doc.ingested_at)}
                      {doc.pages ? ` · ${doc.pages} pages` : ''}
                    </div>
                  </div>
                  <div className="flex items-center gap-2 pt-2" style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}>
                    <Button
                      variant="solid"
                      className="flex-1"
                      onClick={() => router.push(`/workbench?doc=${encodeURIComponent(doc.id)}`)}
                    >
                      Resume
                    </Button>
                    <Button
                      variant="ghost"
                      onClick={() => void remove(doc)}
                      disabled={deleting === doc.id}
                      aria-label={`Delete ${doc.filename}`}
                    >
                      {deleting === doc.id ? <Spinner size={13} /> : <Trash2 size={14} aria-hidden />}
                    </Button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>

        <div
          className="flex justify-between gap-4 px-4 py-[10px] text-[11px] opacity-55"
          style={{ borderTop: 'var(--brd-w) solid var(--brd)' }}
        >
          <span>{documents ? `${documents.length} document${documents.length === 1 ? '' : 's'}` : '—'}</span>
        </div>
      </div>
    </main>
  )
}
