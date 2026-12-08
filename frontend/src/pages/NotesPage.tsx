import { useCallback, useEffect, useState } from 'react'
import {
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Flame,
  Heart,
  Image as ImageIcon,
  MessageCircle,
  Search,
  SearchCheck,
  Share2,
} from 'lucide-react'
import { api, getErrorMessage } from '../api/client'
import { EmptyState } from '../components/EmptyState'
import { NoteDetailDrawer } from '../components/NoteDetailDrawer'
import { Select } from '../components/Select'
import { StatusBadge } from '../components/StatusBadge'
import { useI18n } from '../i18n/I18nContext'
import type { NoteOut, TopicOut } from '../types/api'
import { formatDateTime, formatHeat, formatNumber, safeExternalUrl } from '../utils/format'

const PAGE_SIZE = 20

export function NotesPage() {
  const { locale, t } = useI18n()
  const [topics, setTopics] = useState<TopicOut[]>([])
  const [notes, setNotes] = useState<NoteOut[]>([])
  const [total, setTotal] = useState(0)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const [q, setQ] = useState('')
  const [debouncedQ, setDebouncedQ] = useState('')
  const [topicId, setTopicId] = useState<string>('')
  const [reported, setReported] = useState<string>('')
  const [minHeat, setMinHeat] = useState<string>('')
  const [sort, setSort] = useState<
    'heat' | 'published_desc' | 'published_asc' | 'seen_desc' | 'seen_asc'
  >('heat')
  const [offset, setOffset] = useState(0)

  const cycleColumnSort = (col: 'published' | 'seen') => {
    setOffset(0)
    if (col === 'published') {
      setSort((prev) =>
        prev === 'published_desc'
          ? 'published_asc'
          : prev === 'published_asc'
            ? 'heat'
            : 'published_desc',
      )
      return
    }
    setSort((prev) =>
      prev === 'seen_desc' ? 'seen_asc' : prev === 'seen_asc' ? 'heat' : 'seen_desc',
    )
  }

  const getSortHint = (col: 'published' | 'seen') => {
    const descKey = col === 'published' ? 'published_desc' : 'seen_desc'
    const ascKey = col === 'published' ? 'published_asc' : 'seen_asc'
    if (sort === descKey) return t('notes.sortHintDesc')
    if (sort === ascKey) return t('notes.sortHintAsc')
    return t('notes.sortHintDefault')
  }

  const renderSortIcon = (col: 'published' | 'seen') => {
    const descKey = col === 'published' ? 'published_desc' : 'seen_desc'
    const ascKey = col === 'published' ? 'published_asc' : 'seen_asc'
    if (sort === descKey) return <ArrowDown className="h-3.5 w-3.5 text-[#FF2442]" />
    if (sort === ascKey) return <ArrowUp className="h-3.5 w-3.5 text-[#FF2442]" />
    return <ArrowUpDown className="h-3.5 w-3.5 text-slate-400" />
  }

  const [selectedNote, setSelectedNote] = useState<NoteOut | null>(null)

  useEffect(() => {
    api
      .listTopics()
      .then(setTopics)
      .catch(() => {})
  }, [])

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQ(q)
      setOffset(0)
    }, 250)
    return () => window.clearTimeout(timer)
  }, [q])

  const loadNotes = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.listNotes({
        q: debouncedQ || undefined,
        topic_id: topicId || undefined,
        reported: reported === '' ? undefined : reported,
        min_heat: minHeat !== '' ? Number(minHeat) : undefined,
        sort,
        limit: PAGE_SIZE,
        offset,
      })
      setNotes(res.items)
      setTotal(res.total)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [debouncedQ, topicId, reported, minHeat, sort, offset])

  useEffect(() => {
    void loadNotes()
  }, [loadNotes])

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">{t('notes.title')}</h1>
      </div>

      {/* Filters Toolbar */}
      <div className="grid grid-cols-2 gap-2.5 rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm sm:gap-3 sm:p-4 lg:grid-cols-12">
        <div className="relative col-span-2 lg:col-span-5">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder={t('notes.searchPlaceholder')}
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm focus:border-[#FF2442] focus:outline-none focus:ring-1 focus:ring-[#FF2442]"
          />
        </div>

        <div className="lg:col-span-3">
          <Select
            ariaLabel={t('notes.filterTopic')}
            value={topicId}
            onChange={(val) => {
              setTopicId(val)
              setOffset(0)
            }}
            className="w-full"
            options={[
              { value: '', label: t('notes.allTopics') },
              ...topics.map((tp) => ({ value: String(tp.id), label: tp.name })),
            ]}
          />
        </div>

        <div className="lg:col-span-2">
          <Select
            ariaLabel={t('notes.filterReported')}
            value={reported}
            onChange={(val) => {
              setReported(val)
              setOffset(0)
            }}
            className="w-full"
            options={[
              { value: '', label: t('notes.allStatus') },
              { value: 'false', label: t('notes.unreportedOnly') },
              { value: 'true', label: t('notes.reportedOnly') },
            ]}
          />
        </div>

        <div className="lg:col-span-2">
          <input
            type="number"
            min={0}
            value={minHeat}
            onChange={(e) => {
              setMinHeat(e.target.value)
              setOffset(0)
            }}
            placeholder={t('notes.minHeatPlaceholder')}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
          />
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {t('notes.loadError')}: {error}
        </div>
      )}

      {loading && notes.length === 0 ? (
        <div className="space-y-3">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="h-20 animate-pulse rounded-xl border border-slate-200 bg-white" />
          ))}
        </div>
      ) : notes.length === 0 ? (
        <EmptyState
          icon={SearchCheck}
          title={t('notes.emptyTitle')}
          description={t('notes.emptyDesc')}
        />
      ) : (
        <>
          {/* Desktop Table */}
          <div className="hidden overflow-hidden rounded-xl border border-[#E2E8F0] bg-white shadow-sm md:block">
            <div className="overflow-x-auto">
              <table className="min-w-full divide-y divide-slate-200 text-sm">
                <thead className="bg-slate-50 text-center text-xs font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-5 py-3 text-center">{t('notes.colNote')}</th>
                    <th className="px-4 py-3 text-center">{t('notes.colEngagement')}</th>
                    <th className="px-4 py-3 text-center">{t('notes.colHeatDelta')}</th>
                    <th className="px-4 py-3 text-center">{t('notes.colStatus')}</th>
                    <th
                      className="px-4 py-3 text-center"
                      aria-sort={
                        sort === 'published_desc'
                          ? 'descending'
                          : sort === 'published_asc'
                            ? 'ascending'
                            : 'none'
                      }
                    >
                      <button
                        type="button"
                        onClick={() => cycleColumnSort('published')}
                        title={getSortHint('published')}
                        className={`inline-flex items-center justify-center gap-1 transition hover:text-slate-900 ${
                          sort === 'published_desc' || sort === 'published_asc'
                            ? 'text-[#FF2442]'
                            : ''
                        }`}
                      >
                        <span>{t('notes.colPublished')}</span>
                        {renderSortIcon('published')}
                      </button>
                    </th>
                    <th
                      className="px-4 py-3 text-center"
                      aria-sort={
                        sort === 'seen_desc'
                          ? 'descending'
                          : sort === 'seen_asc'
                            ? 'ascending'
                            : 'none'
                      }
                    >
                      <button
                        type="button"
                        onClick={() => cycleColumnSort('seen')}
                        title={getSortHint('seen')}
                        className={`inline-flex items-center justify-center gap-1 transition hover:text-slate-900 ${
                          sort === 'seen_desc' || sort === 'seen_asc' ? 'text-[#FF2442]' : ''
                        }`}
                      >
                        <span>{t('notes.colSeen')}</span>
                        {renderSortIcon('seen')}
                      </button>
                    </th>
                    <th className="px-5 py-3 text-center">{t('notes.colActions')}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {notes.map((note) => (
                    <tr key={note.id} className="hover:bg-slate-50/70">
                      <td className="max-w-md px-5 py-4">
                        <button
                          type="button"
                          onClick={() => setSelectedNote(note)}
                          className="line-clamp-1 text-left font-semibold text-slate-900 hover:text-[#FF2442]"
                        >
                          {note.title || note.platform_note_id}
                        </button>
                        <p className="mt-1 line-clamp-1 text-xs text-slate-500">
                          {note.author_name ? `@${note.author_name} · ` : ''}
                          {note.content}
                        </p>
                        <div className="mt-2 flex flex-wrap gap-1">
                          {note.matched_keywords.slice(0, 4).map((kw) => (
                            <span
                              key={kw}
                              className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600"
                            >
                              #{kw}
                            </span>
                          ))}
                          {note.local_images && note.local_images.length > 0 && (
                            <span className="inline-flex items-center gap-1 rounded bg-rose-50 px-1.5 py-0.5 text-[11px] font-medium text-[#BE123C] tabular-nums">
                              <ImageIcon className="h-3 w-3" />
                              {note.local_images.length}
                            </span>
                          )}
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-4 py-4 text-right text-xs text-slate-600 tabular-nums">
                        <div className="inline-grid grid-cols-2 gap-x-3 gap-y-1 text-right">
                          <span className="inline-flex items-center justify-end gap-1">
                            <Heart className="h-3 w-3 text-rose-500" />
                            {formatNumber(note.latest_likes, locale)}
                          </span>
                          <span className="inline-flex items-center justify-end gap-1">
                            <Bookmark className="h-3 w-3 text-amber-500" />
                            {formatNumber(note.latest_collects, locale)}
                          </span>
                          <span className="inline-flex items-center justify-end gap-1">
                            <MessageCircle className="h-3 w-3 text-sky-500" />
                            {formatNumber(note.latest_comments, locale)}
                          </span>
                          <span className="inline-flex items-center justify-end gap-1">
                            <Share2 className="h-3 w-3 text-emerald-500" />
                            {formatNumber(note.latest_shares, locale)}
                          </span>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-4 py-4 text-right tabular-nums">
                        <span className="inline-flex items-center gap-1 text-sm font-bold text-[#0F172A]">
                          <Flame className="h-3.5 w-3.5 text-[#FF2442]" />
                          {formatHeat(note.latest_heat_score, locale)}
                        </span>
                        <div className="mt-1">
                          <span
                            className={`inline-block rounded-full px-2 py-0.5 text-[11px] font-medium ${
                              note.heat_delta > 0
                                ? 'bg-rose-50 text-rose-700'
                                : note.heat_delta < 0
                                  ? 'bg-emerald-50 text-emerald-700'
                                  : 'bg-slate-100 text-slate-600'
                            }`}
                          >
                            {note.heat_delta > 0 ? '+' : ''}
                            {formatHeat(note.heat_delta, locale)}
                          </span>
                        </div>
                      </td>

                      <td className="whitespace-nowrap px-4 py-4">
                        <StatusBadge status={note.last_reported_at ? 'reported' : 'unreported'} />
                      </td>

                      <td className="whitespace-nowrap px-4 py-4 text-right text-xs text-slate-500 tabular-nums">
                        {note.published_at ? formatDateTime(note.published_at, locale) : '—'}
                      </td>

                      <td className="whitespace-nowrap px-4 py-4 text-right text-xs text-slate-500 tabular-nums">
                        {formatDateTime(note.last_seen_at, locale)}
                      </td>

                      <td className="whitespace-nowrap px-5 py-4 text-right">
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => setSelectedNote(note)}
                            className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                          >
                            {t('common.details')}
                          </button>
                          {safeExternalUrl(note.note_url) && (
                            <a
                              href={safeExternalUrl(note.note_url)!}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="rounded-lg border border-slate-200 p-1.5 text-slate-500 hover:border-[#FF2442] hover:text-[#FF2442]"
                              aria-label={t('notes.openOriginal')}
                            >
                              <ExternalLink className="h-3.5 w-3.5" />
                            </a>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          {/* Mobile Sort Bar (< 768px) */}
          <div className="flex items-center gap-2 md:hidden">
            <button
              type="button"
              onClick={() => cycleColumnSort('published')}
              title={getSortHint('published')}
              className={`inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                sort === 'published_desc' || sort === 'published_asc'
                  ? 'border-[#FF2442] bg-[#FFF1F2] text-[#FF2442]'
                  : 'border-slate-200 bg-white text-slate-600'
              }`}
            >
              <span>{t('notes.colPublished')}</span>
              {renderSortIcon('published')}
            </button>
            <button
              type="button"
              onClick={() => cycleColumnSort('seen')}
              title={getSortHint('seen')}
              className={`inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                sort === 'seen_desc' || sort === 'seen_asc'
                  ? 'border-[#FF2442] bg-[#FFF1F2] text-[#FF2442]'
                  : 'border-slate-200 bg-white text-slate-600'
              }`}
            >
              <span>{t('notes.colSeen')}</span>
              {renderSortIcon('seen')}
            </button>
          </div>

          {/* Mobile Cards (< 768px) */}
          <div className="space-y-3 md:hidden">
            {notes.map((note) => (
              <div
                key={note.id}
                className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm"
              >
                <div className="flex items-start justify-between gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedNote(note)}
                    className="min-w-0 flex-1 text-left text-sm font-semibold text-slate-900 hover:text-[#FF2442]"
                  >
                    {note.title || note.platform_note_id}
                  </button>
                  <div className="shrink-0">
                    <StatusBadge status={note.last_reported_at ? 'reported' : 'unreported'} />
                  </div>
                </div>
                <p className="mt-1 line-clamp-2 text-xs text-slate-500">
                  {note.author_name ? `@${note.author_name} · ` : ''}
                  {note.content}
                </p>
                {note.matched_keywords.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-1">
                    {note.matched_keywords.slice(0, 3).map((kw) => (
                      <span
                        key={kw}
                        className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-600"
                      >
                        #{kw}
                      </span>
                    ))}
                  </div>
                )}
                <div className="mt-3 grid grid-cols-4 gap-2 rounded-lg bg-slate-50 p-2 text-center text-[11px] text-slate-600 tabular-nums">
                  <div>
                    <span className="block text-slate-400">{t('notes.likes')}</span>
                    <strong className="text-slate-900">{formatNumber(note.latest_likes, locale)}</strong>
                  </div>
                  <div>
                    <span className="block text-slate-400">{t('notes.collects')}</span>
                    <strong className="text-slate-900">{formatNumber(note.latest_collects, locale)}</strong>
                  </div>
                  <div>
                    <span className="block text-slate-400">{t('notes.heat')}</span>
                    <strong className="text-[#FF2442]">{formatHeat(note.latest_heat_score, locale)}</strong>
                  </div>
                  <div>
                    <span className="block text-slate-400">{t('notes.delta')}</span>
                    <strong
                      className={
                        note.heat_delta > 0
                          ? 'text-rose-700'
                          : note.heat_delta < 0
                            ? 'text-emerald-700'
                            : 'text-slate-600'
                      }
                    >
                      {note.heat_delta > 0 ? '+' : ''}
                      {formatHeat(note.heat_delta, locale)}
                    </strong>
                  </div>
                </div>
                <div className="mt-2.5 flex items-center justify-between text-xs">
                  <button
                    type="button"
                    onClick={() => setSelectedNote(note)}
                    className="-ml-2 rounded-lg px-2 py-1.5 font-semibold text-[#FF2442] hover:bg-[#FFF1F2]"
                  >
                    {t('notes.inspectSnapshots')}
                  </button>
                  {safeExternalUrl(note.note_url) && (
                    <a
                      href={safeExternalUrl(note.note_url)!}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="-mr-2 inline-flex items-center gap-1 rounded-lg px-2 py-1.5 text-slate-500 hover:bg-slate-50 hover:text-slate-900"
                    >
                      {t('notes.sourceLink')} <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>

          {/* Pagination */}
          <div className="flex flex-col items-center gap-2.5 rounded-xl border border-[#E2E8F0] bg-white px-4 py-3 text-xs text-slate-600 sm:flex-row sm:justify-between">
            <span className="tabular-nums">
              {t('notes.showing', {
                from: offset + 1,
                to: Math.min(offset + PAGE_SIZE, total),
                total: formatNumber(total, locale),
              })}
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((p) => Math.max(0, p - PAGE_SIZE))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 font-medium hover:bg-slate-50 disabled:opacity-40 sm:px-2.5 sm:py-1.5"
              >
                <ChevronLeft className="h-3.5 w-3.5" /> {t('notes.prev')}
              </button>
              <span className="tabular-nums font-medium">
                {t('notes.pageInfo', { page: currentPage, total: totalPages })}
              </span>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset((p) => p + PAGE_SIZE)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-2 font-medium hover:bg-slate-50 disabled:opacity-40 sm:px-2.5 sm:py-1.5"
              >
                {t('notes.next')} <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </>
      )}

      <NoteDetailDrawer
        noteId={selectedNote?.id ?? null}
        initialNote={selectedNote}
        onClose={() => setSelectedNote(null)}
        onNoteUpdated={(updatedNote) => {
          setSelectedNote(updatedNote)
          setNotes((prev) => prev.map((n) => (n.id === updatedNote.id ? updatedNote : n)))
        }}
      />
    </div>
  )
}
