import React, { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ArrowLeftRight,
  CalendarClock,
  History,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  Sparkles,
  Tags,
  Trash2,
  X,
} from 'lucide-react'
import { api, getErrorMessage } from '../api/client'
import { Drawer } from '../components/Drawer'
import { EmptyState } from '../components/EmptyState'
import { Modal } from '../components/Modal'
import { Select } from '../components/Select'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/ToastContext'
import { useI18n } from '../i18n/I18nContext'
import type {
  ConnectorMode,
  CrawlRunOut,
  ReportSortBy,
  SearchSort,
  TopicCreate,
  TopicOut,
} from '../types/api'
import { formatDateTime, formatNumber } from '../utils/format'

interface TopicFormState {
  name: string
  platform: string
  keywords: string[]
  keywordInput: string
  connector_mode: ConnectorMode
  max_notes_per_run: number
  search_sort: SearchSort
  max_note_age_days: string
  report_sort_by: ReportSortBy
  custom_prompt: string
  enabled: boolean
}

const DEFAULT_FORM: TopicFormState = {
  name: '',
  platform: 'xiaohongshu',
  keywords: [],
  keywordInput: '',
  connector_mode: 'fixture',
  max_notes_per_run: 20,
  search_sort: 'time_descending',
  max_note_age_days: '',
  report_sort_by: 'recent',
  custom_prompt: '',
  enabled: true,
}

export function TopicsPage() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [topics, setTopics] = useState<TopicOut[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [runningTopicId, setRunningTopicId] = useState<number | null>(null)

  const [modalOpen, setModalOpen] = useState(false)
  const [editingTopic, setEditingTopic] = useState<TopicOut | null>(null)
  const [form, setForm] = useState<TopicFormState>(DEFAULT_FORM)
  const [saving, setSaving] = useState(false)

  const [historyTopic, setHistoryTopic] = useState<TopicOut | null>(null)
  const [runs, setRuns] = useState<CrawlRunOut[]>([])
  const [runsLoading, setRunsLoading] = useState(false)

  const loadTopics = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.listTopics()
      setTopics(res)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void loadTopics()
  }, [loadTopics])

  const openCreateModal = () => {
    setEditingTopic(null)
    setForm(DEFAULT_FORM)
    setModalOpen(true)
  }

  const openEditModal = (topic: TopicOut) => {
    setEditingTopic(topic)
    setForm({
      name: topic.name,
      platform: topic.platform,
      keywords: [...topic.keywords],
      keywordInput: '',
      connector_mode: (topic.connector_mode as ConnectorMode) || 'fixture',
      max_notes_per_run: topic.max_notes_per_run,
      search_sort: (topic.search_sort as SearchSort) || 'general',
      max_note_age_days:
        topic.max_note_age_days !== null && topic.max_note_age_days !== undefined
          ? String(topic.max_note_age_days)
          : '',
      report_sort_by: (topic.report_sort_by as ReportSortBy) || 'heat',
      custom_prompt: topic.custom_prompt ?? '',
      enabled: topic.enabled,
    })
    setModalOpen(true)
  }

  const addKeywordChip = () => {
    const raw = form.keywordInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    if (raw.length === 0) return
    const next = Array.from(new Set([...form.keywords, ...raw]))
    setForm((prev) => ({ ...prev, keywords: next, keywordInput: '' }))
  }

  const removeKeyword = (kw: string) => {
    setForm((prev) => ({ ...prev, keywords: prev.keywords.filter((item) => item !== kw) }))
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    const pendingExtra = form.keywordInput
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean)
    const keywords = Array.from(new Set([...form.keywords, ...pendingExtra]))

    if (!form.name.trim()) {
      pushToast({ title: t('topics.validationName'), variant: 'error' })
      return
    }
    if (keywords.length === 0) {
      pushToast({ title: t('topics.validationKeywords'), variant: 'error' })
      return
    }

    const payload: TopicCreate = {
      name: form.name.trim(),
      platform: form.platform.trim() || 'xiaohongshu',
      keywords,
      connector_mode: form.connector_mode,
      max_notes_per_run: Number(form.max_notes_per_run) || 20,
      search_sort: form.search_sort,
      max_note_age_days: form.max_note_age_days.trim() ? Number(form.max_note_age_days) : null,
      report_sort_by: form.report_sort_by,
      custom_prompt: form.custom_prompt.trim() || null,
      enabled: form.enabled,
      ...(editingTopic
        ? {}
        : { schedule_cron: null, schedule_interval_minutes: null, report_schedule_cron: null }),
    }

    setSaving(true)
    try {
      if (editingTopic) {
        await api.updateTopic(editingTopic.id, payload)
        pushToast({ title: t('topics.toastUpdated'), message: payload.name, variant: 'success' })
      } else {
        await api.createTopic(payload)
        pushToast({ title: t('topics.toastCreated'), message: payload.name, variant: 'success' })
      }
      setModalOpen(false)
      await loadTopics()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleRunNow = async (topic: TopicOut) => {
    setRunningTopicId(topic.id)
    try {
      const res = await api.runTopic(topic.id)
      pushToast({
        title: t('topics.toastRunDone', { name: topic.name, status: res.run.status }),
        message: t('topics.toastRunSummary', {
          fetched: res.run.notes_fetched,
          new: res.new_notes,
          upd: res.updated_notes,
        }),
        variant: res.run.status === 'failed' ? 'error' : 'success',
      })
      await loadTopics()
    } catch (err) {
      pushToast({ title: t('topics.toastRunFailed'), message: getErrorMessage(err), variant: 'error' })
    } finally {
      setRunningTopicId(null)
    }
  }

  const handleToggleEnabled = async (topic: TopicOut) => {
    try {
      await api.updateTopic(topic.id, { enabled: !topic.enabled })
      pushToast({
        title: topic.enabled ? t('topics.toastPaused') : t('topics.toastEnabled'),
        message: topic.name,
        variant: 'info',
      })
      await loadTopics()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const handleDelete = async (topic: TopicOut) => {
    try {
      await api.deleteTopic(topic.id)
      pushToast({ title: t('topics.toastDeleted'), message: topic.name, variant: 'info' })
      await loadTopics()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const openHistory = async (topic: TopicOut) => {
    setHistoryTopic(topic)
    setRunsLoading(true)
    try {
      const res = await api.listRuns({ topic_id: topic.id, limit: 30 })
      setRuns(res)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setRunsLoading(false)
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">{t('topics.title')}</h1>
          <p className="mt-1 text-sm text-slate-500">{t('topics.subtitle')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <Link
            to="/settings?tab=backup"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
          >
            <ArrowLeftRight className="h-3.5 w-3.5" />
            {t('topics.importExport')}
          </Link>
          <button
            type="button"
            onClick={() => void loadTopics()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            {t('common.refresh')}
          </button>
          <button
            type="button"
            onClick={openCreateModal}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-[#E11D38]"
          >
            <Plus className="h-4 w-4" />
            {t('topics.newTopic')}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {t('topics.loadError')}: {error}
        </div>
      )}

      {loading && topics.length === 0 ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-44 animate-pulse rounded-xl border border-slate-200 bg-white" />
          ))}
        </div>
      ) : topics.length === 0 ? (
        <EmptyState
          icon={Tags}
          title={t('topics.emptyTitle')}
          description={t('topics.emptyDesc')}
          action={
            <button
              type="button"
              onClick={openCreateModal}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38]"
            >
              <Plus className="h-4 w-4" />
              {t('topics.createFirst')}
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {topics.map((topic) => (
            <div
              key={topic.id}
              className="flex flex-col justify-between rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm transition-shadow hover:shadow sm:p-5"
            >
              <div>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="break-words text-base font-semibold text-slate-900">{topic.name}</h2>
                      <StatusBadge status={topic.connector_mode} />
                      <StatusBadge status={topic.enabled} />
                      {topic.search_sort === 'time_descending' && (
                        <span className="inline-flex items-center rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700">
                          {t('topics.badgeSortRecent')}
                        </span>
                      )}
                      {topic.search_sort === 'popularity_descending' && (
                        <span className="inline-flex items-center rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-700">
                          {t('topics.badgeSortHot')}
                        </span>
                      )}
                      {topic.max_note_age_days && (
                        <span className="inline-flex items-center rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-medium text-sky-700">
                          {t('topics.badgeMaxAge', { days: topic.max_note_age_days })}
                        </span>
                      )}
                      {topic.custom_prompt && (
                        <span className="inline-flex items-center gap-1 rounded-full border border-violet-200 bg-violet-50 px-2 py-0.5 text-[11px] font-medium text-violet-700">
                          <Sparkles className="h-3 w-3" />
                          {t('topics.hasCustomPrompt')}
                        </span>
                      )}
                    </div>
                    <p className="mt-1 text-xs text-slate-500">
                      {t('topics.platform')}: <span className="font-medium text-slate-700">{topic.platform}</span> ·{' '}
                      {t('topics.maxPerRun')}{' '}
                      <span className="tabular-nums font-medium text-slate-700">
                        {topic.max_notes_per_run}
                      </span>{' '}
                      {t('topics.notesUnit')} · {t('topics.storedNotes')}{' '}
                      <span className="tabular-nums font-medium text-slate-700">
                        {formatNumber(topic.note_count, locale)}
                      </span>
                    </p>
                  </div>
                </div>

                {/* Keywords */}
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {topic.keywords.map((kw) => (
                    <span
                      key={kw}
                      className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-medium text-slate-700"
                    >
                      {kw}
                    </span>
                  ))}
                </div>

                {/* Topic Custom Prompt Preview (if set) */}
                {topic.custom_prompt && (
                  <p className="mt-3 line-clamp-2 rounded-lg border border-violet-100 bg-violet-50/40 px-3 py-2 text-xs text-slate-700">
                    {topic.custom_prompt}
                  </p>
                )}

                {/* Decoupled Schedule Link & Last Run */}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 bg-[#F8FAFC] px-3 py-2.5 text-xs text-slate-600">
                  <span>
                    {t('topics.lastRun')}: {formatDateTime(topic.last_run_at, locale)}
                  </span>
                  <Link
                    to={`/schedules?topic_id=${topic.id}`}
                    className="inline-flex items-center gap-1.5 py-1 font-semibold text-[#FF2442] hover:underline"
                  >
                    <CalendarClock className="h-3.5 w-3.5" />
                    {t('topics.manageSchedules', { count: topic.schedule_count ?? 0 })}
                  </Link>
                </div>
              </div>

              {/* Action Bar */}
              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3.5">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={runningTopicId === topic.id}
                    onClick={() => void handleRunNow(topic)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50 sm:py-1.5"
                  >
                    <Play className="h-3.5 w-3.5" />
                    {runningTopicId === topic.id ? t('topics.running') : t('topics.runNow')}
                  </button>
                  <button
                    type="button"
                    onClick={() => void openHistory(topic)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 sm:py-1.5"
                  >
                    <History className="h-3.5 w-3.5" />
                    {t('topics.history')}
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void handleToggleEnabled(topic)}
                    className="rounded-lg border border-slate-200 px-2.5 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50 sm:py-1.5"
                  >
                    {topic.enabled ? t('common.pause') : t('common.enable')}
                  </button>
                  <button
                    type="button"
                    onClick={() => openEditModal(topic)}
                    className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 sm:p-1.5"
                    aria-label={`${t('common.edit')} ${topic.name}`}
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDelete(topic)}
                    className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 sm:p-1.5"
                    aria-label={`${t('common.delete')} ${topic.name}`}
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Create / Edit Modal (Topic Content Only — Decoupled from Scheduling) */}
      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={
          editingTopic
            ? t('topics.modalEditTitle', { name: editingTopic.name })
            : t('topics.modalCreateTitle')
        }
        subtitle={t('topics.modalSubtitle')}
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('topics.fieldName')}</label>
              <input
                type="text"
                required
                value={form.name}
                onChange={(e) => setForm((p) => ({ ...p, name: e.target.value }))}
                placeholder={t('topics.fieldNamePlaceholder')}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#FF2442] focus:outline-none focus:ring-1 focus:ring-[#FF2442]"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('topics.fieldPlatform')}</label>
              <Select
                ariaLabel={t('topics.fieldPlatform')}
                value={form.platform}
                onChange={(val) => setForm((p) => ({ ...p, platform: val }))}
                className="mt-1 w-full"
                options={[
                  { value: 'xiaohongshu', label: t('topics.platformXhs') },
                  { value: 'rss', label: t('topics.platformRss') },
                ]}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('topics.fieldSearchSort')}
              </label>
              <Select
                ariaLabel={t('topics.fieldSearchSort')}
                value={form.search_sort}
                onChange={(val) => setForm((p) => ({ ...p, search_sort: val as SearchSort }))}
                className="mt-1 w-full"
                options={[
                  { value: 'time_descending', label: t('topics.sortTimeDesc') },
                  { value: 'general', label: t('topics.sortGeneral') },
                  { value: 'popularity_descending', label: t('topics.sortPopularityDesc') },
                ]}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('topics.fieldMaxAgeDays')}
              </label>
              <input
                type="number"
                min={1}
                max={365}
                placeholder={t('topics.maxAgeUnlimited')}
                value={form.max_note_age_days}
                onChange={(e) => setForm((p) => ({ ...p, max_note_age_days: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums focus:border-[#FF2442] focus:outline-none"
              />
              <div className="mt-1.5 flex flex-wrap gap-1">
                {[
                  { label: t('topics.maxAgeUnlimited'), val: '' },
                  { label: t('topics.maxAgeDaysSuffix', { days: 1 }), val: '1' },
                  { label: t('topics.maxAgeDaysSuffix', { days: 3 }), val: '3' },
                  { label: t('topics.maxAgeDaysSuffix', { days: 7 }), val: '7' },
                ].map((opt) => (
                  <button
                    key={opt.label}
                    type="button"
                    onClick={() => setForm((p) => ({ ...p, max_note_age_days: opt.val }))}
                    className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      form.max_note_age_days === opt.val
                        ? 'bg-[#0F172A] text-white'
                        : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('topics.fieldReportSort')}
              </label>
              <Select
                ariaLabel={t('topics.fieldReportSort')}
                value={form.report_sort_by}
                onChange={(val) => setForm((p) => ({ ...p, report_sort_by: val as ReportSortBy }))}
                className="mt-1 w-full"
                options={[
                  { value: 'recent', label: t('topics.reportSortRecent') },
                  { value: 'heat', label: t('topics.reportSortHeat') },
                ]}
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700">{t('topics.fieldKeywords')}</label>
            <div className="mt-1 flex gap-2">
              <input
                type="text"
                value={form.keywordInput}
                onChange={(e) => setForm((p) => ({ ...p, keywordInput: e.target.value }))}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    addKeywordChip()
                  }
                }}
                placeholder={t('topics.keywordPlaceholder')}
                className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-[#FF2442] focus:outline-none"
              />
              <button
                type="button"
                onClick={addKeywordChip}
                className="shrink-0 whitespace-nowrap rounded-lg border border-slate-300 bg-slate-50 px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
              >
                {t('topics.addKeyword')}
              </button>
            </div>
            {form.keywords.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {form.keywords.map((kw) => (
                  <span
                    key={kw}
                    className="inline-flex items-center gap-1 rounded-full bg-[#FFF1F2] px-2.5 py-1 text-xs font-medium text-[#BE123C]"
                  >
                    {kw}
                    <button
                      type="button"
                      onClick={() => removeKeyword(kw)}
                      className="rounded-full p-0.5 hover:bg-[#FFE4E6]"
                      aria-label={`${t('common.delete')} ${kw}`}
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('topics.fieldMode')}</label>
              <Select
                ariaLabel={t('topics.fieldMode')}
                value={form.connector_mode}
                onChange={(val) =>
                  setForm((p) => ({ ...p, connector_mode: val as ConnectorMode }))
                }
                className="mt-1 w-full"
                options={[
                  { value: 'live_api', label: t('topics.modeLive') },
                  { value: 'fixture', label: t('topics.modeFixture') },
                  { value: 'rss_stub', label: t('topics.modeRss') },
                ]}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('topics.fieldMaxNotes')}</label>
              <input
                type="number"
                min={1}
                max={100}
                value={form.max_notes_per_run}
                onChange={(e) =>
                  setForm((p) => ({ ...p, max_notes_per_run: Number(e.target.value) }))
                }
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums focus:border-[#FF2442] focus:outline-none"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('topics.fieldSearchSort')}
              </label>
              <Select
                ariaLabel={t('topics.fieldSearchSort')}
                value={form.search_sort}
                onChange={(val) => setForm((p) => ({ ...p, search_sort: val as SearchSort }))}
                className="mt-1 w-full"
                options={[
                  { value: 'time_descending', label: t('topics.sortTimeDesc') },
                  { value: 'general', label: t('topics.sortGeneral') },
                  { value: 'popularity_descending', label: t('topics.sortPopularityDesc') },
                ]}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('topics.fieldMaxAgeDays')}
              </label>
              <input
                type="number"
                min={1}
                max={365}
                placeholder={t('topics.maxAgeUnlimited')}
                value={form.max_note_age_days}
                onChange={(e) => setForm((p) => ({ ...p, max_note_age_days: e.target.value }))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums focus:border-[#FF2442] focus:outline-none"
              />
              <div className="mt-1.5 flex flex-wrap gap-1">
                {[
                  { label: t('topics.maxAgeUnlimited'), val: '' },
                  { label: t('topics.maxAgeDaysSuffix', { days: 1 }), val: '1' },
                  { label: t('topics.maxAgeDaysSuffix', { days: 3 }), val: '3' },
                  { label: t('topics.maxAgeDaysSuffix', { days: 7 }), val: '7' },
                ].map((opt) => (
                  <button
                    key={opt.label}
                    type="button"
                    onClick={() => setForm((p) => ({ ...p, max_note_age_days: opt.val }))}
                    className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                      form.max_note_age_days === opt.val
                        ? 'bg-[#0F172A] text-white'
                        : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('topics.fieldReportSort')}
              </label>
              <Select
                ariaLabel={t('topics.fieldReportSort')}
                value={form.report_sort_by}
                onChange={(val) => setForm((p) => ({ ...p, report_sort_by: val as ReportSortBy }))}
                className="mt-1 w-full"
                options={[
                  { value: 'recent', label: t('topics.reportSortRecent') },
                  { value: 'heat', label: t('topics.reportSortHeat') },
                ]}
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('topics.fieldCustomPrompt')}
            </label>
            <textarea
              rows={3}
              value={form.custom_prompt}
              onChange={(e) => setForm((p) => ({ ...p, custom_prompt: e.target.value }))}
              placeholder={t('topics.fieldCustomPromptPlaceholder')}
              className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-xs focus:border-[#FF2442] focus:outline-none"
            />
            <p className="mt-1 text-[11px] text-slate-500">{t('topics.fieldCustomPromptHint')}</p>
          </div>

          <div>
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={form.enabled}
                onChange={(e) => setForm((p) => ({ ...p, enabled: e.target.checked }))}
                className="h-4 w-4 rounded border-slate-300 text-[#FF2442] focus:ring-[#FF2442]"
              />
              {t('topics.fieldEnabled')}
            </label>
            <p className="mt-1 pl-6 text-[11px] text-slate-500">{t('topics.fieldEnabledHint')}</p>
          </div>

          <div className="flex justify-end gap-2.5 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              {saving
                ? t('common.saving')
                : editingTopic
                  ? t('topics.saveChanges')
                  : t('topics.createTopic')}
            </button>
          </div>
        </form>
      </Modal>

      {/* Run History Drawer */}
      <Drawer
        open={historyTopic !== null}
        onClose={() => setHistoryTopic(null)}
        title={
          historyTopic
            ? t('topics.historyTitle', { name: historyTopic.name })
            : t('topics.history')
        }
        subtitle={t('topics.historySubtitle')}
      >
        {runsLoading ? (
          <div className="space-y-3">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="h-16 animate-pulse rounded-xl bg-slate-100" />
            ))}
          </div>
        ) : runs.length === 0 ? (
          <EmptyState
            icon={History}
            title={t('topics.historyEmpty')}
            description={t('topics.historyEmptyDesc')}
          />
        ) : (
          <div className="space-y-3">
            {runs.map((run) => (
              <div
                key={run.id}
                className="rounded-xl border border-slate-200 bg-white p-4 text-xs shadow-sm"
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <StatusBadge status={run.status} />
                    <span className="font-semibold text-slate-900">
                      {t('topics.runLabel', { id: run.id })}
                    </span>
                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
                      {run.trigger_type === 'scheduled'
                        ? t('topics.triggerScheduled')
                        : t('topics.triggerManual')}
                    </span>
                  </div>
                  <span className="text-slate-500 tabular-nums">
                    {formatDateTime(run.started_at, locale)}
                  </span>
                </div>
                <div className="mt-2.5 grid grid-cols-3 gap-2 rounded-lg bg-slate-50 p-2.5 text-center">
                  <div>
                    <span className="block text-[11px] text-slate-500">{t('topics.fetched')}</span>
                    <span className="text-sm font-bold text-slate-900 tabular-nums">
                      {run.notes_fetched}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[11px] text-slate-500">{t('topics.new')}</span>
                    <span className="text-sm font-bold text-emerald-700 tabular-nums">
                      +{run.notes_new}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[11px] text-slate-500">{t('topics.updated')}</span>
                    <span className="text-sm font-bold text-indigo-700 tabular-nums">
                      {run.notes_updated}
                    </span>
                  </div>
                </div>
                {run.error_message && (
                  <p className="mt-2 rounded-md bg-rose-50 p-2 text-[11px] text-rose-700">
                    {run.error_message}
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </Drawer>
    </div>
  )
}
