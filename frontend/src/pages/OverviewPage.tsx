import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  ArrowRight,
  Cpu,
  ExternalLink,
  FileBarChart2,
  Flame,
  KeyRound,
  Plus,
  RefreshCw,
  SearchCheck,
  Tags,
} from 'lucide-react'
import { api, getErrorMessage } from '../api/client'
import { EmptyState } from '../components/EmptyState'
import { KpiCard } from '../components/KpiCard'
import { NoteDetailDrawer } from '../components/NoteDetailDrawer'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/ToastContext'
import { useI18n } from '../i18n/I18nContext'
import type { NoteOut, OverviewOut } from '../types/api'
import { formatDateTime, formatHeat, formatNumber, formatRelativeTime, safeExternalUrl } from '../utils/format'

export function OverviewPage() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [data, setData] = useState<OverviewOut | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selectedNote, setSelectedNote] = useState<NoteOut | null>(null)

  const loadOverview = useCallback(async (silent = false) => {
    if (!silent) setLoading(true)
    setError(null)
    try {
      const res = await api.getOverview()
      setData(res)
    } catch (err) {
      const msg = getErrorMessage(err)
      setError(msg)
      if (silent) {
        pushToast({ title: t('overview.refreshFailed'), message: msg, variant: 'error' })
      }
    } finally {
      setLoading(false)
    }
  }, [pushToast, t])

  useEffect(() => {
    void loadOverview()
  }, [loadOverview])

  return (
    <div className="space-y-6">
      {/* Page Header */}
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">{t('overview.title')}</h1>
          <p className="mt-1 text-sm text-slate-500">{t('overview.subtitle')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => void loadOverview(true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            {t('common.refresh')}
          </button>
          <Link
            to="/topics"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
          >
            <Plus className="h-3.5 w-3.5" />
            {t('overview.manageTopics')}
          </Link>
          <Link
            to="/reports"
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-[#E11D38]"
          >
            <FileBarChart2 className="h-3.5 w-3.5" />
            {t('overview.generateReport')}
          </Link>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {t('overview.loadError')}: {error}
        </div>
      )}

      {/* KPI Grid */}
      {loading && !data ? (
        <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-5">
          {Array.from({ length: 5 }).map((_, i) => (
            <div
              key={i}
              className={`h-24 animate-pulse rounded-xl border border-slate-200 bg-white sm:h-28 ${
                i === 4 ? 'col-span-2 lg:col-span-1' : ''
              }`}
            />
          ))}
        </div>
      ) : (
        <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-5">
          <KpiCard
            label={t('overview.kpi.totalNotes')}
            value={formatNumber(data?.total_notes ?? 0, locale)}
            icon={SearchCheck}
            accent="coral"
            hint={t('overview.kpi.totalNotesHint')}
          />
          <KpiCard
            label={t('overview.kpi.activeTopics')}
            value={formatNumber(data?.active_topics ?? 0, locale)}
            icon={Tags}
            accent="indigo"
            hint={t('overview.kpi.activeTopicsHint')}
          />
          <KpiCard
            label={t('overview.kpi.totalRuns')}
            value={formatNumber(data?.total_runs ?? 0, locale)}
            icon={Activity}
            accent="slate"
            hint={t('overview.kpi.totalRunsHint')}
          />
          <KpiCard
            label={t('overview.kpi.reports')}
            value={formatNumber(data?.total_reports ?? 0, locale)}
            icon={FileBarChart2}
            accent="emerald"
            hint={t('overview.kpi.reportsHint')}
          />
          <KpiCard
            label={t('overview.kpi.avgHeat')}
            value={formatHeat(data?.avg_heat_score ?? 0, locale)}
            icon={Flame}
            accent="amber"
            hint={t('overview.kpi.avgHeatHint')}
            className="col-span-2 lg:col-span-1"
          />
        </div>
      )}

      {/* Health Cards: Active LLM & Active Credential */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 flex-1 items-center gap-2.5">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
                <Cpu className="h-4 w-4" />
              </div>
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-slate-900">{t('overview.activeLlm')}</h2>
                <p className="text-xs text-slate-500">{t('overview.activeLlmDesc')}</p>
              </div>
            </div>
            <Link
              to="/settings?tab=llm"
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap py-1 text-xs font-semibold text-[#FF2442] hover:text-[#BE123C]"
            >
              {t('overview.configure')} <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
          {data?.active_llm ? (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3.5">
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-slate-900">
                  {data.active_llm.name}
                </p>
                <p className="truncate text-xs text-slate-500">
                  {data.active_llm.model} · {data.active_llm.provider_type}
                </p>
              </div>
              <StatusBadge
                status={data.active_llm.last_test_status || 'active'}
                label={
                  data.active_llm.last_test_status
                    ? `${t('overview.testPrefix')}: ${data.active_llm.last_test_status === 'ok' ? t('badge.ok') : t('badge.error')}`
                    : t('common.active')
                }
              />
            </div>
          ) : (
            <div className="mt-4 rounded-lg border border-dashed border-amber-200 bg-amber-50/70 p-3.5 text-xs text-amber-800">
              {t('overview.noActiveLlm')}
            </div>
          )}
        </div>

        <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
          <div className="flex items-start justify-between gap-3">
            <div className="flex min-w-0 flex-1 items-center gap-2.5">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#FFF1F2] text-[#FF2442]">
                <KeyRound className="h-4 w-4" />
              </div>
              <div className="min-w-0">
                <h2 className="text-sm font-semibold text-slate-900">{t('overview.activeCred')}</h2>
                <p className="text-xs text-slate-500">{t('overview.activeCredDesc')}</p>
              </div>
            </div>
            <Link
              to="/settings?tab=credentials"
              className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap py-1 text-xs font-semibold text-[#FF2442] hover:text-[#BE123C]"
            >
              {t('overview.manage')} <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
          {data?.active_credential ? (
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-100 bg-slate-50 p-3.5">
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-slate-900">
                  {data.active_credential.name}
                </p>
                <p className="truncate font-mono text-xs text-slate-500">
                  {data.active_credential.cookie_preview || t('overview.maskedSession')}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <StatusBadge status={data.active_credential.status} />
              </div>
            </div>
          ) : (
            <div className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-3.5 text-xs text-slate-600">
              {t('overview.noActiveCred')}
            </div>
          )}
        </div>
      </div>

      {/* Main Two-Column Section: Recent Runs & Top Trending Notes */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Recent Crawl Runs */}
        <section className="rounded-xl border border-[#E2E8F0] bg-white shadow-sm xl:col-span-5">
          <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3.5 sm:px-5 sm:py-4">
            <div className="min-w-0">
              <h2 className="text-sm font-semibold text-slate-900">{t('overview.recentRuns')}</h2>
              <p className="text-xs text-slate-500">{t('overview.recentRunsDesc')}</p>
            </div>
            <Link
              to="/topics"
              className="shrink-0 whitespace-nowrap py-1 text-xs font-semibold text-[#FF2442] hover:text-[#BE123C]"
            >
              {t('overview.viewTopics')}
            </Link>
          </div>
          {data && data.recent_runs.length > 0 ? (
            <>
              <div className="divide-y divide-slate-100 sm:hidden">
                {data.recent_runs.map((run) => (
                  <div key={run.id} className="space-y-1.5 px-4 py-3 text-xs">
                    <div className="flex items-start justify-between gap-2">
                      <p className="min-w-0 flex-1 font-medium text-slate-900">
                        {run.topic_name || `#${run.topic_id}`}
                      </p>
                      <StatusBadge status={run.status} />
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span>
                        {run.trigger_type === 'scheduled'
                          ? t('topics.triggerScheduled')
                          : t('topics.triggerManual')}{' '}
                        · {formatNumber(run.notes_fetched, locale)} (+{run.notes_new} {t('overview.newAbbr')} /{' '}
                        {run.notes_updated} {t('overview.updAbbr')})
                      </span>
                      <span className="tabular-nums">{formatRelativeTime(run.started_at, locale)}</span>
                    </div>
                  </div>
                ))}
              </div>
              <div className="hidden overflow-x-auto sm:block">
                <table className="min-w-full divide-y divide-slate-100 text-xs">
                  <thead>
                    <tr className="bg-slate-50/70 text-left text-slate-500">
                      <th className="whitespace-nowrap px-4 py-2.5 font-medium">{t('overview.colTopic')}</th>
                      <th className="whitespace-nowrap px-3 py-2.5 font-medium">{t('overview.colStatus')}</th>
                      <th className="whitespace-nowrap px-3 py-2.5 text-right font-medium">{t('overview.colFetched')}</th>
                      <th className="whitespace-nowrap px-4 py-2.5 text-right font-medium">{t('overview.colStarted')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {data.recent_runs.map((run) => (
                      <tr key={run.id} className="hover:bg-slate-50/60">
                        <td className="px-4 py-3">
                          <p className="font-medium text-slate-900">
                            {run.topic_name || `#${run.topic_id}`}
                          </p>
                          <p className="text-[11px] text-slate-500">
                            {run.trigger_type === 'scheduled'
                              ? t('topics.triggerScheduled')
                              : t('topics.triggerManual')}{' '}
                            · +{run.notes_new} {t('overview.newAbbr')} / {run.notes_updated}{' '}
                            {t('overview.updAbbr')}
                          </p>
                        </td>
                        <td className="px-3 py-3">
                          <StatusBadge status={run.status} />
                        </td>
                        <td className="px-3 py-3 text-right font-semibold text-slate-700 tabular-nums">
                          {formatNumber(run.notes_fetched, locale)}
                        </td>
                        <td className="whitespace-nowrap px-4 py-3 text-right text-slate-500 tabular-nums">
                          {formatRelativeTime(run.started_at, locale)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          ) : (
            <div className="p-5">
              <EmptyState
                icon={Activity}
                title={t('overview.noRuns')}
                description={t('overview.noRunsDesc')}
                action={
                  <Link
                    to="/topics"
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#E11D38]"
                  >
                    {t('overview.goToTopics')}
                  </Link>
                }
              />
            </div>
          )}
        </section>

        {/* Top Trending Notes */}
        <section className="rounded-xl border border-[#E2E8F0] bg-white shadow-sm xl:col-span-7">
          <div className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3.5 sm:px-5 sm:py-4">
            <div className="min-w-0">
              <h2 className="text-sm font-semibold text-slate-900">{t('overview.topNotes')}</h2>
              <p className="text-xs text-slate-500">{t('overview.topNotesDesc')}</p>
            </div>
            <Link
              to="/notes"
              className="shrink-0 whitespace-nowrap py-1 text-xs font-semibold text-[#FF2442] hover:text-[#BE123C]"
            >
              {t('overview.exploreAll')}
            </Link>
          </div>
          {data && data.top_notes.length > 0 ? (
            <div className="divide-y divide-slate-100">
              {data.top_notes.map((note) => (
                <div
                  key={note.id}
                  className="flex flex-col gap-3 px-4 py-3.5 transition-colors hover:bg-slate-50/70 sm:flex-row sm:items-center sm:justify-between sm:px-5"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-start gap-2 sm:items-center">
                      <button
                        type="button"
                        onClick={() => setSelectedNote(note)}
                        className="line-clamp-2 min-w-0 flex-1 text-left text-sm font-semibold text-slate-900 hover:text-[#FF2442] sm:line-clamp-1"
                      >
                        {note.title || note.platform_note_id}
                      </button>
                      {safeExternalUrl(note.note_url) && (
                        <a
                          href={safeExternalUrl(note.note_url)!}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="-m-1 shrink-0 p-1.5 text-slate-400 hover:text-[#FF2442]"
                          aria-label={t('notes.openOriginal')}
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                        </a>
                      )}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500">
                      <span>{note.author_name ? `@${note.author_name}` : note.platform}</span>
                      <span className="tabular-nums">
                        {t('overview.likes')} {formatNumber(note.latest_likes, locale)}
                      </span>
                      <span className="tabular-nums">
                        {t('overview.collects')} {formatNumber(note.latest_collects, locale)}
                      </span>
                      <span className="tabular-nums">
                        {t('overview.seen')} {formatDateTime(note.last_seen_at, locale)}
                      </span>
                    </div>
                  </div>
                  <div className="flex shrink-0 items-center justify-between gap-2.5 sm:justify-end">
                    <div className="rounded-lg border border-[#FFE4E6] bg-[#FFF1F2] px-2.5 py-1 text-right">
                      <span className="block text-[10px] font-medium uppercase text-[#BE123C]">
                        {t('overview.heat')}
                      </span>
                      <span className="text-sm font-bold text-[#0F172A] tabular-nums">
                        {formatHeat(note.latest_heat_score, locale)}
                      </span>
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedNote(note)}
                      className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 sm:px-2.5 sm:py-1.5"
                    >
                      {t('common.inspect')}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="p-5">
              <EmptyState
                icon={Flame}
                title={t('overview.noNotes')}
                description={t('overview.noNotesDesc')}
              />
            </div>
          )}
        </section>
      </div>

      <NoteDetailDrawer
        noteId={selectedNote?.id ?? null}
        initialNote={selectedNote}
        onClose={() => setSelectedNote(null)}
      />
    </div>
  )
}
