import { useEffect, useState } from 'react'
import {
  Ban,
  Bookmark,
  ExternalLink,
  Flame,
  Heart,
  Image as ImageIcon,
  MessageCircle,
  RefreshCw,
  Share2,
  TrendingUp,
} from 'lucide-react'
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api, getErrorMessage } from '../api/client'
import { useI18n } from '../i18n/I18nContext'
import type { NoteDetailResponse, NoteOut } from '../types/api'
import { formatDateTime, formatFullDateTime, formatHeat, formatNumber, safeExternalUrl } from '../utils/format'
import { Drawer } from './Drawer'
import { StatusBadge } from './StatusBadge'
import { useToast } from './ToastContext'

interface NoteDetailDrawerProps {
  noteId: number | null
  initialNote?: NoteOut | null
  onClose: () => void
  onNoteUpdated?: (note: NoteOut) => void
}

export function NoteDetailDrawer({
  noteId,
  initialNote,
  onClose,
  onNoteUpdated,
}: NoteDetailDrawerProps) {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [detail, setDetail] = useState<NoteDetailResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [blockingAuthor, setBlockingAuthor] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!noteId) {
      setDetail(null)
      setError(null)
      return
    }
    let active = true
    setLoading(true)
    setError(null)
    api
      .getNoteDetail(noteId)
      .then((res) => {
        if (active) setDetail(res)
      })
      .catch((err) => {
        if (active) setError(getErrorMessage(err))
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => {
      active = false
    }
  }, [noteId])

  const note = detail?.note ?? initialNote ?? null
  const snapshots = detail?.snapshots ?? []
  const localImages = note?.local_images ?? []
  const remoteImageUrls = note?.image_urls ?? []

  const handleRefreshNote = async () => {
    if (!note || refreshing) return
    setRefreshing(true)
    try {
      const updated = await api.refreshNote(note.id, false)
      setDetail(updated)
      onNoteUpdated?.(updated.note)
      pushToast({
        title: t('noteDrawer.refreshSuccess'),
        message: t('noteDrawer.refreshSuccessMsg', { count: updated.note.local_images?.length ?? 0 }),
        variant: 'success',
      })
    } catch (err) {
      pushToast({
        title: t('noteDrawer.refreshError'),
        message: getErrorMessage(err),
        variant: 'error',
      })
    } finally {
      setRefreshing(false)
    }
  }

  const handleBlockAuthor = async () => {
    if (!note?.author_name || blockingAuthor) return
    setBlockingAuthor(true)
    try {
      await api.addBlockedAuthor(note.author_name)
      pushToast({
        title: t('noteDrawer.blockAuthorSuccess', { author: note.author_name }),
        variant: 'success',
      })
    } catch (err) {
      pushToast({
        title: t('common.saveFailed'),
        message: getErrorMessage(err),
        variant: 'error',
      })
    } finally {
      setBlockingAuthor(false)
    }
  }
  const chartData = [...snapshots]
    .sort((a, b) => new Date(a.captured_at).getTime() - new Date(b.captured_at).getTime())
    .map((snap) => ({
      time: formatDateTime(snap.captured_at, locale),
      heat_score: snap.heat_score,
      likes: snap.likes,
      collects: snap.collects,
      comments: snap.comments,
    }))

  return (
    <Drawer
      open={noteId !== null}
      onClose={onClose}
      title={note?.title || t('noteDrawer.defaultTitle')}
      subtitle={
        note
          ? `${note.platform.toUpperCase()} · ID: ${note.platform_note_id}${
              note.author_name ? ` · @${note.author_name}` : ''
            }`
          : t('noteDrawer.loadingMeta')
      }
      maxWidthClass="max-w-2xl"
    >
      {loading && !detail && (
        <div className="space-y-4">
          <div className="h-24 animate-pulse rounded-xl bg-slate-100" />
          <div className="h-44 animate-pulse rounded-xl bg-slate-100" />
          <div className="h-48 animate-pulse rounded-xl bg-slate-100" />
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {t('noteDrawer.loadError')}: {error}
        </div>
      )}

      {note && (
        <div className="space-y-6">
          {/* Top Metrics */}
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-5 sm:gap-3">
            <div className="col-span-2 rounded-xl border border-[#FFE4E6] bg-[#FFF1F2] p-3 sm:col-span-1">
              <div className="flex items-center gap-1.5 text-xs font-medium text-[#BE123C]">
                <Flame className="h-3.5 w-3.5" /> {t('noteDrawer.heat')}
              </div>
              <p className="mt-1 text-lg font-bold text-[#0F172A] tabular-nums">
                {formatHeat(note.latest_heat_score, locale)}
              </p>
              <p
                className={`text-[11px] font-medium tabular-nums ${
                  note.heat_delta > 0
                    ? 'text-rose-700'
                    : note.heat_delta < 0
                      ? 'text-emerald-700'
                      : 'text-slate-600'
                }`}
              >
                {note.heat_delta >= 0 ? '+' : ''}
                {formatHeat(note.heat_delta, locale)} {t('noteDrawer.deltaSuffix')}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
                <Heart className="h-3.5 w-3.5 text-rose-500" /> {t('noteDrawer.likes')}
              </div>
              <p className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
                {formatNumber(note.latest_likes, locale)}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
                <Bookmark className="h-3.5 w-3.5 text-amber-500" /> {t('noteDrawer.collects')}
              </div>
              <p className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
                {formatNumber(note.latest_collects, locale)}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
                <MessageCircle className="h-3.5 w-3.5 text-sky-500" /> {t('noteDrawer.comments')}
              </div>
              <p className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
                {formatNumber(note.latest_comments, locale)}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
              <div className="flex items-center gap-1.5 text-xs font-medium text-slate-500">
                <Share2 className="h-3.5 w-3.5 text-emerald-500" /> {t('noteDrawer.shares')}
              </div>
              <p className="mt-1 text-lg font-bold text-slate-900 tabular-nums">
                {formatNumber(note.latest_shares, locale)}
              </p>
            </div>
          </div>

          {/* Link & Badges */}
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={note.last_reported_at ? 'reported' : 'unreported'} />
              <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-700">
                {note.note_type}
              </span>
              {note.matched_keywords.map((kw) => (
                <span
                  key={kw}
                  className="rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700"
                >
                  #{kw}
                </span>
              ))}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {note.author_name && (
                <button
                  type="button"
                  onClick={() => void handleBlockAuthor()}
                  disabled={blockingAuthor}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 transition hover:bg-rose-100 disabled:opacity-50"
                >
                  <Ban className="h-3.5 w-3.5" />
                  {t('noteDrawer.blockAuthorBtn')}
                </button>
              )}
              <button
                type="button"
                onClick={handleRefreshNote}
                disabled={refreshing}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} />
                {refreshing ? t('noteDrawer.refreshing') : t('noteDrawer.refreshBtn')}
              </button>
              {safeExternalUrl(note.note_url) && (
                <a
                  href={safeExternalUrl(note.note_url)!}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-[#E11D38]"
                >
                  {t('noteDrawer.openOriginal')}
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
            </div>
          </div>

          {/* Content */}
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              {t('noteDrawer.contentHeading')}
            </h3>
            <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
              {note.content || t('noteDrawer.noContent')}
            </p>
            {note.tags.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-1.5 border-t border-slate-100 pt-3">
                {note.tags.map((tag) => (
                  <span
                    key={tag}
                    className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-slate-600"
                  >
                    {tag.startsWith('#') ? tag : `#${tag}`}
                  </span>
                ))}
              </div>
            )}
            <div className="mt-4 grid grid-cols-1 gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500 sm:grid-cols-3">
              <div>
                {t('noteDrawer.published')}: {formatFullDateTime(note.published_at, locale)}
              </div>
              <div>
                {t('noteDrawer.firstSeen')}: {formatDateTime(note.first_seen_at, locale)}
              </div>
              <div>
                {t('noteDrawer.lastSeen')}: {formatDateTime(note.last_seen_at, locale)}
              </div>
            </div>
          </div>

          {/* Hot Comments */}
          {note.top_comments && note.top_comments.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                {t('noteDrawer.hotComments')} ({note.top_comments.length})
              </h3>
              <ul className="mt-2.5 space-y-2">
                {note.top_comments.map((c, idx) => (
                  <li
                    key={`${idx}-${c.author ?? 'anon'}`}
                    className="rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-xs text-slate-700"
                  >
                    <div className="flex items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span className="font-semibold text-slate-700">
                        @{c.author || '匿名用户'}
                      </span>
                      <span className="tabular-nums">👍 {c.likes ?? 0}</span>
                    </div>
                    <p className="mt-1 whitespace-pre-wrap leading-relaxed">{c.content}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {/* Local Images Gallery */}
          {(localImages.length > 0 || remoteImageUrls.length > 0) && (
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex items-center justify-between gap-2">
                <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                  <ImageIcon className="h-3.5 w-3.5 text-[#FF2442]" />
                  {t('noteDrawer.imagesHeading', { count: localImages.length })}
                </h3>
                {localImages.length === 0 && remoteImageUrls.length > 0 && (
                  <span className="text-[11px] text-amber-600">
                    {t('noteDrawer.imagesNotDownloaded', { count: remoteImageUrls.length })}
                  </span>
                )}
              </div>
              {localImages.length > 0 && (
                <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                  {localImages.map((img) => (
                    <a
                      key={img.index}
                      href={img.url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="group relative overflow-hidden rounded-lg border border-slate-200 bg-slate-50"
                    >
                      <img
                        src={img.url}
                        alt={`${note.title || note.platform_note_id} #${img.index + 1}`}
                        loading="lazy"
                        className="h-40 w-full object-cover transition duration-200 group-hover:scale-105"
                      />
                      <span className="absolute bottom-1.5 right-1.5 rounded bg-slate-900/75 px-1.5 py-0.5 text-[10px] font-medium text-white tabular-nums">
                        #{img.index + 1} · {Math.max(1, Math.round(img.size_bytes / 1024))} KB
                      </span>
                    </a>
                  ))}
                </div>
              )}
            </div>
          )}

          {/* Snapshot Trend Chart */}
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                <TrendingUp className="h-4 w-4 text-[#FF2442]" />
                {t('noteDrawer.snapshotsHeading', { count: snapshots.length })}
              </h3>
            </div>

            {chartData.length > 0 ? (
              <>
                <div className="mt-4 h-52 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <LineChart data={chartData} margin={{ top: 5, right: 12, left: -12, bottom: 5 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                      <XAxis dataKey="time" tick={{ fontSize: 11, fill: '#64748B' }} />
                      <YAxis tick={{ fontSize: 11, fill: '#64748B' }} />
                      <Tooltip
                        contentStyle={{
                          borderRadius: '0.75rem',
                          borderColor: '#E2E8F0',
                          fontSize: '12px',
                        }}
                      />
                      <Line
                        type="monotone"
                        dataKey="heat_score"
                        name={t('noteDrawer.chartHeat')}
                        stroke="#FF2442"
                        strokeWidth={2}
                        dot={{ r: 3 }}
                      />
                      <Line
                        type="monotone"
                        dataKey="likes"
                        name={t('noteDrawer.chartLikes')}
                        stroke="#0F172A"
                        strokeWidth={1.5}
                        dot={{ r: 2 }}
                      />
                    </LineChart>
                  </ResponsiveContainer>
                </div>

                <div className="mt-4 overflow-x-auto">
                  <table className="min-w-full divide-y divide-slate-200 text-xs">
                    <thead>
                      <tr className="text-left text-slate-500">
                        <th className="whitespace-nowrap py-2 pr-3 font-medium">{t('noteDrawer.colCaptured')}</th>
                        <th className="whitespace-nowrap px-3 py-2 font-medium">{t('noteDrawer.colKeyword')}</th>
                        <th className="whitespace-nowrap px-3 py-2 text-right font-medium">{t('noteDrawer.colLikes')}</th>
                        <th className="whitespace-nowrap px-3 py-2 text-right font-medium">{t('noteDrawer.colCollects')}</th>
                        <th className="whitespace-nowrap px-3 py-2 text-right font-medium">{t('noteDrawer.colComments')}</th>
                        <th className="whitespace-nowrap py-2 pl-3 text-right font-medium">{t('noteDrawer.colHeat')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {snapshots.map((snap) => (
                        <tr key={snap.id} className="text-slate-700">
                          <td className="whitespace-nowrap py-2 pr-3 tabular-nums">
                            {formatDateTime(snap.captured_at, locale)}
                          </td>
                          <td className="px-3 py-2 text-slate-500">{snap.keyword || '—'}</td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {formatNumber(snap.likes, locale)}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {formatNumber(snap.collects, locale)}
                          </td>
                          <td className="px-3 py-2 text-right tabular-nums">
                            {formatNumber(snap.comments, locale)}
                          </td>
                          <td className="py-2 pl-3 text-right font-semibold text-[#FF2442] tabular-nums">
                            {formatHeat(snap.heat_score, locale)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            ) : (
              <p className="mt-3 text-xs text-slate-500">{t('noteDrawer.noSnapshots')}</p>
            )}
          </div>
        </div>
      )}
    </Drawer>
  )
}
