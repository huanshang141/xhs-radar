import React, { useCallback, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import {
  ArrowLeftRight,
  CalendarClock,
  Clock,
  FileBarChart2,
  Pencil,
  Play,
  Plus,
  Radar,
  RefreshCw,
  Trash2,
} from 'lucide-react'
import { api, getErrorMessage } from '../api/client'
import { CronBuilder } from '../components/CronBuilder'
import { EmptyState } from '../components/EmptyState'
import { Modal } from '../components/Modal'
import { Select } from '../components/Select'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/ToastContext'
import { useI18n } from '../i18n/I18nContext'
import type {
  ScheduleJobCreate,
  ScheduleJobOut,
  ScheduleJobType,
  ScheduleTriggerType,
  TopicOut,
} from '../types/api'
import { formatDateTime } from '../utils/format'

export function SchedulesPage() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTopicFilter = searchParams.get('topic_id') || ''

  const [jobs, setJobs] = useState<ScheduleJobOut[]>([])
  const [topics, setTopics] = useState<TopicOut[]>([])
  const [loading, setLoading] = useState(true)
  const [runningId, setRunningId] = useState<number | null>(null)

  const [typeFilter, setTypeFilter] = useState<string>('')
  const [topicFilter, setTopicFilter] = useState<string>(initialTopicFilter)

  // Modal state
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<ScheduleJobOut | null>(null)
  const [name, setName] = useState('')
  const [jobType, setJobType] = useState<ScheduleJobType>('crawl')
  const [topicIds, setTopicIds] = useState<number[]>([])
  const [triggerType, setTriggerType] = useState<ScheduleTriggerType>('cron')
  const [intervalMinutes, setIntervalMinutes] = useState<number>(360)
  const [cronExpr, setCronExpr] = useState<string>('0 9 * * *')
  const [timezone, setTimezone] = useState<string>('Asia/Shanghai')
  const [maxNotesOverride, setMaxNotesOverride] = useState<string>('')
  const [reportDays, setReportDays] = useState<number>(7)
  const [includeReported, setIncludeReported] = useState(false)
  const [enabled, setEnabled] = useState(true)
  const [saving, setSaving] = useState(false)

  const loadAll = useCallback(async () => {
    setLoading(true)
    try {
      const [jobsRes, topicsRes] = await Promise.all([
        api.listSchedules({
          topic_id: topicFilter || undefined,
          job_type: typeFilter || undefined,
        }),
        api.listTopics(),
      ])
      setJobs(jobsRes)
      setTopics(topicsRes)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [topicFilter, typeFilter, pushToast])

  useEffect(() => {
    void loadAll()
  }, [loadAll])

  const openCreate = () => {
    setEditing(null)
    setName('')
    setJobType('crawl')
    setTopicIds(
      topicFilter ? [Number(topicFilter)] : topics[0]?.id ? [topics[0].id] : [],
    )
    setTriggerType('cron')
    setIntervalMinutes(360)
    setCronExpr('0 9 * * *')
    setTimezone('Asia/Shanghai')
    setMaxNotesOverride('')
    setReportDays(7)
    setIncludeReported(false)
    setEnabled(true)
    setModalOpen(true)
  }

  const openEdit = (job: ScheduleJobOut) => {
    setEditing(job)
    setName(job.name)
    setJobType((job.job_type as ScheduleJobType) || 'crawl')
    const initialIds =
      job.topic_ids && job.topic_ids.length > 0
        ? job.topic_ids
        : job.topic_id
          ? [job.topic_id]
          : []
    setTopicIds(initialIds)
    setTriggerType((job.trigger_type as ScheduleTriggerType) || 'interval')
    setIntervalMinutes(job.interval_minutes ?? 360)
    setCronExpr(job.cron_expr || '0 9 * * *')
    setTimezone(job.timezone || 'Asia/Shanghai')
    setMaxNotesOverride(job.max_notes_per_run ? String(job.max_notes_per_run) : '')
    setReportDays(job.report_days ?? 7)
    setIncludeReported(job.include_already_reported)
    setEnabled(job.enabled)
    setModalOpen(true)
  }

  const toggleTopicId = (tid: number) => {
    setTopicIds((prev) =>
      prev.includes(tid) ? prev.filter((item) => item !== tid) : [...prev, tid],
    )
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (jobType === 'crawl' && topicIds.length === 0) {
      pushToast({ title: t('schedules.validationTopicRequired'), variant: 'error' })
      return
    }
    const payload: ScheduleJobCreate = {
      name: name.trim(),
      job_type: jobType,
      topic_id: topicIds.length === 1 ? topicIds[0] : null,
      topic_ids: topicIds,
      trigger_type: triggerType,
      interval_minutes: triggerType === 'interval' ? Number(intervalMinutes) || 360 : null,
      cron_expr: triggerType === 'cron' ? cronExpr.trim() : null,
      timezone,
      max_notes_per_run:
        jobType === 'crawl' && maxNotesOverride.trim() ? Number(maxNotesOverride) : null,
      report_days: jobType === 'report' ? Number(reportDays) || 7 : 7,
      include_already_reported: jobType === 'report' ? includeReported : false,
      enabled,
    }

    setSaving(true)
    try {
      if (editing) {
        await api.updateSchedule(editing.id, payload)
        pushToast({ title: t('schedules.toastUpdated'), message: payload.name, variant: 'success' })
      } else {
        await api.createSchedule(payload)
        pushToast({ title: t('schedules.toastCreated'), message: payload.name, variant: 'success' })
      }
      setModalOpen(false)
      await loadAll()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleRunNow = async (job: ScheduleJobOut) => {
    setRunningId(job.id)
    try {
      const res = await api.runSchedule(job.id)
      pushToast({
        title: t('schedules.toastRunDone'),
        message: `${job.name} (${res.job.last_status || 'ok'})`,
        variant: res.job.last_status === 'failed' ? 'error' : 'success',
      })
      await loadAll()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setRunningId(null)
    }
  }

  const handleToggle = async (job: ScheduleJobOut) => {
    try {
      await api.updateSchedule(job.id, { enabled: !job.enabled })
      pushToast({
        title: job.enabled ? t('schedules.toastPaused') : t('schedules.toastEnabled'),
        message: job.name,
        variant: 'info',
      })
      await loadAll()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const handleDelete = async (job: ScheduleJobOut) => {
    try {
      await api.deleteSchedule(job.id)
      pushToast({ title: t('schedules.toastDeleted'), message: job.name, variant: 'info' })
      await loadAll()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">{t('schedules.title')}</h1>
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
            onClick={() => void loadAll()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            {t('common.refresh')}
          </button>
          <button
            type="button"
            onClick={openCreate}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-[#E11D38]"
          >
            <Plus className="h-4 w-4" />
            {t('schedules.newJob')}
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-col gap-3 rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
        <div className="grid w-full grid-cols-3 rounded-lg border border-slate-200 bg-slate-50 p-0.5 sm:inline-flex sm:w-auto">
          {[
            ['', t('schedules.filterAll')],
            ['crawl', t('schedules.filterCrawl')],
            ['report', t('schedules.filterReport')],
          ].map(([val, label]) => (
            <button
              key={val}
              type="button"
              onClick={() => setTypeFilter(val)}
              className={`rounded-md px-3 py-1.5 text-center text-xs font-semibold transition ${
                typeFilter === val
                  ? 'bg-[#0F172A] text-white'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <Select
          ariaLabel={t('schedules.fieldTopic')}
          value={topicFilter}
          onChange={(val) => {
            setTopicFilter(val)
            setSearchParams(val ? { topic_id: val } : {})
          }}
          size="sm"
          className="w-full sm:w-auto sm:min-w-[160px]"
          options={[
            { value: '', label: t('schedules.filterTopicAll') },
            ...topics.map((tp) => ({ value: String(tp.id), label: tp.name })),
          ]}
        />
      </div>

      {loading && jobs.length === 0 ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="h-40 animate-pulse rounded-xl border border-slate-200 bg-white" />
          ))}
        </div>
      ) : jobs.length === 0 ? (
        <EmptyState
          icon={CalendarClock}
          title={t('schedules.emptyTitle')}
          description={t('schedules.emptyDesc')}
          action={
            <button
              type="button"
              onClick={openCreate}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38]"
            >
              <Plus className="h-4 w-4" />
              {t('schedules.createFirst')}
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {jobs.map((job) => (
            <div
              key={job.id}
              className="flex flex-col justify-between rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5"
            >
              <div>
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                          job.job_type === 'report'
                            ? 'bg-indigo-50 text-indigo-700'
                            : 'bg-[#FFF1F2] text-[#BE123C]'
                        }`}
                      >
                        {job.job_type === 'report' ? (
                          <FileBarChart2 className="h-3 w-3" />
                        ) : (
                          <Radar className="h-3 w-3" />
                        )}
                        {job.job_type === 'report'
                          ? t('schedules.typeReport')
                          : t('schedules.typeCrawl')}
                      </span>
                      <h2 className="break-words text-base font-semibold text-slate-900">{job.name}</h2>
                      <StatusBadge status={job.enabled} />
                      {job.last_status && <StatusBadge status={job.last_status} />}
                    </div>
                    <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
                      <span>{t('schedules.fieldTopic')}:</span>
                      {job.topic_names && job.topic_names.length > 0 ? (
                        job.topic_names.map((tname) => (
                          <span
                            key={tname}
                            className="rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700"
                          >
                            {tname}
                          </span>
                        ))
                      ) : (
                        <strong className="font-medium text-slate-700">
                          {job.topic_name || t('schedules.crossTopic')}
                        </strong>
                      )}
                    </div>
                  </div>
                </div>

                {/* Human-readable schedule box */}
                <div className="mt-3 rounded-lg border border-slate-100 bg-[#F8FAFC] p-3 text-xs">
                  <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                    <Clock className="h-3.5 w-3.5 text-[#FF2442]" />
                    <span>{locale === 'zh-CN' ? job.human_schedule_zh : job.human_schedule_en}</span>
                  </div>
                  <div className="mt-2 grid grid-cols-1 gap-1.5 text-[11px] text-slate-500 sm:grid-cols-2">
                    <div>
                      {t('schedules.lastRun')}: {formatDateTime(job.last_run_at, locale)}
                    </div>
                    <div>
                      {t('schedules.nextRun')}: {formatDateTime(job.next_run_at, locale)}
                    </div>
                  </div>
                  {job.cron_expr && (
                    <p className="mt-1.5 font-mono text-[10px] text-slate-400">
                      Cron: {job.cron_expr} ({job.timezone})
                    </p>
                  )}
                </div>

                {job.last_error && (
                  <p className="mt-2 rounded-md bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700">
                    {job.last_error}
                  </p>
                )}
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3.5">
                <button
                  type="button"
                  disabled={runningId === job.id}
                  onClick={() => void handleRunNow(job)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50 sm:py-1.5"
                >
                  <Play className="h-3.5 w-3.5" />
                  {runningId === job.id ? t('schedules.running') : t('schedules.runNow')}
                </button>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void handleToggle(job)}
                    className="rounded-lg border border-slate-200 px-2.5 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50 sm:py-1.5"
                  >
                    {job.enabled ? t('common.pause') : t('common.enable')}
                  </button>
                  <button
                    type="button"
                    onClick={() => openEdit(job)}
                    className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 sm:p-1.5"
                    aria-label={`${t('common.edit')} ${job.name}`}
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDelete(job)}
                    className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 sm:p-1.5"
                    aria-label={`${t('common.delete')} ${job.name}`}
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Create / Edit Modal */}
      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={
          editing
            ? t('schedules.modalEdit', { name: editing.name })
            : t('schedules.modalCreate')
        }
        maxWidthClass="max-w-2xl"
      >
        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('schedules.fieldName')}
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t('schedules.fieldNamePlaceholder')}
                className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('schedules.fieldType')}
              </label>
              <Select
                ariaLabel={t('schedules.fieldType')}
                value={jobType}
                onChange={(val) => setJobType(val as ScheduleJobType)}
                className="mt-1 w-full"
                options={[
                  { value: 'crawl', label: t('schedules.typeCrawl') },
                  { value: 'report', label: t('schedules.typeReport') },
                ]}
              />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-2">
              <label className="block text-xs font-semibold text-slate-700">
                {t('schedules.fieldTopic')}
                <span className="ml-1.5 font-normal text-slate-400">
                  ({t('schedules.selectedCount', { count: topicIds.length })})
                </span>
              </label>
              {topics.length > 0 && (
                <div className="flex items-center gap-2 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setTopicIds(topics.map((tp) => tp.id))}
                    className="font-medium text-slate-600 hover:text-[#FF2442]"
                  >
                    {t('schedules.selectAllTopics')}
                  </button>
                  <span className="text-slate-300">|</span>
                  <button
                    type="button"
                    onClick={() => setTopicIds([])}
                    className="font-medium text-slate-500 hover:text-slate-800"
                  >
                    {t('schedules.clearTopics')}
                  </button>
                </div>
              )}
            </div>
            <div
              role="group"
              aria-label={t('schedules.fieldTopic')}
              className="mt-1.5 flex flex-wrap gap-2 rounded-xl border border-slate-200 bg-slate-50/50 p-2.5"
            >
              {topics.map((tp) => {
                const selected = topicIds.includes(tp.id)
                return (
                  <button
                    key={tp.id}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleTopicId(tp.id)}
                    className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition ${
                      selected
                        ? 'border-[#FF2442] bg-[#FFF1F2] font-semibold text-[#BE123C] shadow-sm'
                        : 'border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50'
                    }`}
                  >
                    <span>{tp.name}</span>
                  </button>
                )
              })}
            </div>
            {jobType === 'report' && topicIds.length === 0 && (
              <p className="mt-1 text-[11px] text-slate-500">{t('schedules.reportAllTopicsHint')}</p>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {jobType === 'crawl' ? (
              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  {t('schedules.fieldMaxNotes')}
                </label>
                <input
                  type="number"
                  min={1}
                  max={100}
                  value={maxNotesOverride}
                  onChange={(e) => setMaxNotesOverride(e.target.value)}
                  placeholder="20"
                  className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 tabular-nums"
                />
              </div>
            ) : (
              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  {t('schedules.fieldReportDays')}
                </label>
                <input
                  type="number"
                  min={1}
                  max={365}
                  value={reportDays}
                  onChange={(e) => setReportDays(Number(e.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 tabular-nums"
                />
              </div>
            )}
          </div>

          {/* Trigger Type */}
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('schedules.fieldTrigger')}
            </label>
            <div className="mt-1.5 grid grid-cols-2 gap-1.5 rounded-xl border border-slate-200/80 bg-slate-100/80 p-1">
              <button
                type="button"
                onClick={() => setTriggerType('cron')}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  triggerType === 'cron'
                    ? 'bg-white text-[#BE123C] shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {t('schedules.triggerCron')}
              </button>
              <button
                type="button"
                onClick={() => setTriggerType('interval')}
                className={`rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  triggerType === 'interval'
                    ? 'bg-white text-[#BE123C] shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {t('schedules.triggerInterval')}
              </button>
            </div>
          </div>

          {triggerType === 'cron' ? (
            <CronBuilder
              value={cronExpr}
              timezone={timezone}
              onChange={setCronExpr}
              onTimezoneChange={setTimezone}
            />
          ) : (
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('schedules.fieldIntervalMin')}
              </label>
              <input
                type="number"
                min={5}
                value={intervalMinutes}
                onChange={(e) => setIntervalMinutes(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
              />
            </div>
          )}

          {jobType === 'report' && (
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={includeReported}
                onChange={(e) => setIncludeReported(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
              />
              {t('schedules.fieldIncludeReported')}
            </label>
          )}

          <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
            />
            {t('schedules.fieldEnabled')}
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              {saving ? t('common.saving') : t('common.save')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
