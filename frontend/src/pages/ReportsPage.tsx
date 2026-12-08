import React, { useCallback, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Clock,
  ExternalLink,
  Eye,
  FileBarChart2,
  FileText,
  Lightbulb,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
} from 'lucide-react'
import { api, getErrorMessage } from '../api/client'
import { EmptyState } from '../components/EmptyState'
import { Modal } from '../components/Modal'
import { NoteDetailDrawer } from '../components/NoteDetailDrawer'
import { Select } from '../components/Select'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/ToastContext'
import { useI18n } from '../i18n/I18nContext'
import type { TranslationKey } from '../i18n/zh-CN'
import type { ChannelOut, ReportOut, ReportTaskOut, TopicOut } from '../types/api'
import { formatDateTime, safeExternalUrl } from '../utils/format'

export function ReportsPage() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [reports, setReports] = useState<ReportOut[]>([])
  const [tasks, setTasks] = useState<ReportTaskOut[]>([])
  const [viewMode, setViewMode] = useState<'reports' | 'tasks'>('reports')
  const [topics, setTopics] = useState<TopicOut[]>([])
  const [channels, setChannels] = useState<ChannelOut[]>([])
  const [selectedReport, setSelectedReport] = useState<ReportOut | null>(null)
  const [loading, setLoading] = useState(true)
  const [detailLoading, setDetailLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [showMarkdown, setShowMarkdown] = useState(false)
  const prevActiveTaskIdsRef = useRef<Set<number>>(new Set())
  const detailSectionRef = useRef<HTMLElement | null>(null)

  // Generate Modal state
  const [genOpen, setGenOpen] = useState(false)
  const [genTopicId, setGenTopicId] = useState<string>('')
  const [genDays, setGenDays] = useState(7)
  const [genIncludeReported, setGenIncludeReported] = useState(false)
  const [genIncludeImages, setGenIncludeImages] = useState(true)
  const [genIncludeComments, setGenIncludeComments] = useState(false)
  const [genChannelIds, setGenChannelIds] = useState<number[]>([])
  const [genDryRun, setGenDryRun] = useState(true)
  const [genExtractiveFallback, setGenExtractiveFallback] = useState(true)
  const [genPromptOverride, setGenPromptOverride] = useState('')
  const [generating, setGenerating] = useState(false)

  // Dispatch state
  const [dispatchOpen, setDispatchOpen] = useState(false)
  const [dispatchChannelIds, setDispatchChannelIds] = useState<number[]>([])
  const [dispatchDryRun, setDispatchDryRun] = useState(true)
  const [dispatching, setDispatching] = useState(false)
  const [previewNoteId, setPreviewNoteId] = useState<number | null>(null)

  const loadReports = useCallback(async (selectId?: number) => {
    setLoading(true)
    setError(null)
    try {
      const [reportsRes, tasksRes, topicsRes, channelsRes] = await Promise.all([
        api.listReports({ limit: 50 }),
        api.listReportTasks(50),
        api.listTopics(),
        api.listChannels(),
      ])
      setReports(reportsRes)
      setTasks(tasksRes)
      prevActiveTaskIdsRef.current = new Set(
        tasksRes.filter((tk) => tk.status === 'queued' || tk.status === 'running').map((tk) => tk.id),
      )
      setTopics(topicsRes)
      setChannels(channelsRes)

      const targetId = selectId ?? selectedReport?.id ?? reportsRes[0]?.id
      if (targetId) {
        try {
          const detail = await api.getReportDetail(targetId)
          setSelectedReport(detail)
        } catch {
          setSelectedReport(reportsRes[0] ?? null)
        }
      } else {
        setSelectedReport(null)
      }
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [selectedReport?.id])

  useEffect(() => {
    void loadReports()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const hasActiveTasks = tasks.some((tk) => tk.status === 'queued' || tk.status === 'running')

  useEffect(() => {
    if (!hasActiveTasks) return
    let mounted = true
    const timer = window.setInterval(async () => {
      try {
        const nextTasks = await api.listReportTasks(50)
        if (!mounted) return
        setTasks(nextTasks)

        const prevActive = prevActiveTaskIdsRef.current
        const newlyDone = nextTasks.filter(
          (tk) => prevActive.has(tk.id) && (tk.status === 'completed' || tk.status === 'failed'),
        )
        prevActiveTaskIdsRef.current = new Set(
          nextTasks.filter((tk) => tk.status === 'queued' || tk.status === 'running').map((tk) => tk.id),
        )

        if (newlyDone.length > 0) {
          const completed = newlyDone.filter((tk) => tk.status === 'completed')
          const failed = newlyDone.filter((tk) => tk.status === 'failed')
          for (const tk of completed) {
            pushToast({
              title: t('reports.toastGenerated'),
              message: tk.message || tk.topic_name,
              variant: 'success',
            })
          }
          for (const tk of failed) {
            pushToast({
              title: t('reports.toastGenFailed'),
              message: tk.error_message || tk.topic_name,
              variant: 'error',
            })
          }
          if (completed.length > 0) {
            const latestId = completed[0].report_id ?? undefined
            void loadReports(latestId)
          }
        }
      } catch {
        // Ignore transient poll errors
      }
    }, 2000)
    return () => {
      mounted = false
      window.clearInterval(timer)
    }
  }, [hasActiveTasks, loadReports, pushToast, t])

  const selectReport = async (reportId: number) => {
    setDetailLoading(true)
    if (window.innerWidth < 1024) {
      detailSectionRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
    try {
      const detail = await api.getReportDetail(reportId)
      setSelectedReport(detail)
    } catch (err) {
      pushToast({ title: t('reports.loadError'), message: getErrorMessage(err), variant: 'error' })
    } finally {
      setDetailLoading(false)
    }
  }

  const toggleChannel = (setList: React.Dispatch<React.SetStateAction<number[]>>, id: number) => {
    setList((prev) => (prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]))
  }

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault()
    setGenerating(true)
    try {
      const createdTask = await api.generateReportAsync({
        topic_id: genTopicId ? Number(genTopicId) : null,
        days: Number(genDays) || 7,
        include_already_reported: genIncludeReported,
        include_images: genIncludeImages,
        include_comments: genIncludeComments,
        channel_ids: genChannelIds.length > 0 ? genChannelIds : null,
        dry_run: genDryRun,
        allow_extractive_fallback: genExtractiveFallback,
        custom_prompt_override: genPromptOverride.trim() || null,
      })
      setTasks((prev) => [createdTask, ...prev.filter((tk) => tk.id !== createdTask.id)])
      prevActiveTaskIdsRef.current.add(createdTask.id)
      setGenOpen(false)
      setGenPromptOverride('')
      setViewMode('tasks')
      pushToast({
        title: t('reports.toastTaskQueued'),
        message: t('reports.toastTaskQueuedMsg'),
        variant: 'info',
      })
    } catch (err) {
      pushToast({ title: t('reports.toastGenFailed'), message: getErrorMessage(err), variant: 'error' })
    } finally {
      setGenerating(false)
    }
  }

  const openDispatchModal = () => {
    setDispatchChannelIds(channels.filter((c) => c.enabled).map((c) => c.id))
    setDispatchDryRun(true)
    setDispatchOpen(true)
  }

  const handleDispatch = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!selectedReport) return
    setDispatching(true)
    try {
      const res = await api.dispatchReport(selectedReport.id, {
        channel_ids: dispatchChannelIds.length > 0 ? dispatchChannelIds : null,
        dry_run: dispatchDryRun,
      })
      setSelectedReport(res.report)
      setReports((prev) => prev.map((r) => (r.id === res.report.id ? res.report : r)))
      pushToast({
        title: dispatchDryRun ? t('reports.toastDryComplete') : t('reports.toastDispatched'),
        message: t('reports.toastDispatchDetail', {
          status: res.report.dispatch_status,
          count: res.results.length,
        }),
        variant: res.report.dispatch_status === 'failed' ? 'error' : 'success',
      })
      setDispatchOpen(false)
    } catch (err) {
      pushToast({ title: t('reports.toastDispatchFailed'), message: getErrorMessage(err), variant: 'error' })
    } finally {
      setDispatching(false)
    }
  }

  const handlePreviewNote = async (platformNoteId?: string, noteUrl?: string) => {
    const matchedItem = selectedReport?.items?.find(
      (it) =>
        (noteUrl && it.note_url === noteUrl) ||
        (platformNoteId && it.note_url.includes(platformNoteId)),
    )
    if (matchedItem) {
      setPreviewNoteId(matchedItem.note_id)
      return
    }
    if (!platformNoteId) {
      pushToast({ title: t('reports.previewNotFound'), variant: 'error' })
      return
    }
    try {
      const detail = await api.getNoteByPlatformId(platformNoteId)
      setPreviewNoteId(detail.note.id)
    } catch {
      pushToast({ title: t('reports.previewNotFound'), variant: 'error' })
    }
  }

  const enabledChannels = channels.filter((c) => c.enabled)
  const cannotDispatch = enabledChannels.length === 0 && dispatchChannelIds.length === 0
  const structured = selectedReport?.structured_json ?? {}
  const analysisMeta = structured.analysis_meta
  const highlights = Array.isArray(structured.user_interest_highlights)
    ? structured.user_interest_highlights
    : []
  const keyInsights = Array.isArray(structured.key_insights) ? structured.key_insights : []
  const recommendedActions = Array.isArray(structured.recommended_actions)
    ? structured.recommended_actions
    : []

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">{t('reports.title')}</h1>
        </div>
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={() => void loadReports()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 shadow-sm hover:bg-slate-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            {t('common.refresh')}
          </button>
          <button
            type="button"
            onClick={() => setGenOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-[#E11D38]"
          >
            <Plus className="h-4 w-4" />
            {t('reports.generateBtn')}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {t('reports.loadError')}: {error}
        </div>
      )}

      {/* View Switcher: Generated Reports vs Async Task Progress */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="grid w-full grid-cols-2 rounded-xl border border-slate-200 bg-slate-100/80 p-1 sm:inline-flex sm:w-auto">
          <button
            type="button"
            onClick={() => setViewMode('reports')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition sm:py-1.5 ${
              viewMode === 'reports'
                ? 'bg-white text-[#0F172A] shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <FileBarChart2 className="h-3.5 w-3.5" />
            {t('reports.tabReports')} ({reports.length})
          </button>
          <button
            type="button"
            onClick={() => setViewMode('tasks')}
            className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-semibold transition sm:py-1.5 ${
              viewMode === 'tasks'
                ? 'bg-white text-[#0F172A] shadow-sm'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            <Activity className="h-3.5 w-3.5" />
            {t('reports.tabTasks')} ({tasks.length})
            {tasks.filter((tk) => tk.status === 'queued' || tk.status === 'running').length > 0 && (
              <span className="ml-0.5 inline-flex h-4 min-w-[16px] items-center justify-center rounded-full bg-[#FF2442] px-1 text-[10px] font-bold text-white animate-pulse">
                {tasks.filter((tk) => tk.status === 'queued' || tk.status === 'running').length}
              </span>
            )}
          </button>
        </div>
      </div>

      {viewMode === 'tasks' ? (
        tasks.length === 0 ? (
          <EmptyState
            icon={Activity}
            title={t('reports.tasksEmptyTitle')}
            description={t('reports.tasksEmptyDesc')}
            action={
              <button
                type="button"
                onClick={() => setGenOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38]"
              >
                <Plus className="h-4 w-4" />
                {t('reports.generateBtn')}
              </button>
            }
          />
        ) : (
          <div className="space-y-3">
            {tasks.map((task) => {
              const isActive = task.status === 'queued' || task.status === 'running'
              const isFailed = task.status === 'failed'
              const isCompleted = task.status === 'completed'
              const statusKey = `reports.taskStatus.${task.status}` as TranslationKey
              const stageKey = `reports.taskStage.${task.stage}` as TranslationKey
              const statusLabel =
                task.status === 'queued' ||
                task.status === 'running' ||
                task.status === 'completed' ||
                task.status === 'failed'
                  ? t(statusKey)
                  : task.status
              const stageLabel =
                task.stage === 'queued' ||
                task.stage === 'loading_notes' ||
                task.stage === 'calling_llm' ||
                task.stage === 'saving_report' ||
                task.stage === 'dispatching' ||
                task.stage === 'completed' ||
                task.stage === 'failed'
                  ? t(stageKey)
                  : task.stage

              return (
                <div
                  key={task.id}
                  className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
                >
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                            isCompleted
                              ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                              : isFailed
                                ? 'border-rose-200 bg-rose-50 text-rose-700'
                                : 'border-sky-200 bg-sky-50 text-sky-700'
                          }`}
                        >
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              isCompleted
                                ? 'bg-emerald-500'
                                : isFailed
                                  ? 'bg-rose-500'
                                  : 'bg-sky-500 animate-ping'
                            }`}
                          />
                          {statusLabel}
                        </span>
                        <h3 className="text-sm font-semibold text-slate-900">
                          #{task.id} · {task.topic_name}
                        </h3>
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                          {stageLabel}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600">
                        {task.message || stageLabel}
                      </p>
                      <div className="flex flex-wrap items-center gap-4 text-[11px] text-slate-400 tabular-nums">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="h-3 w-3" />
                          {t('reports.taskCreatedAt')}: {formatDateTime(task.created_at, locale)}
                        </span>
                        {task.finished_at && (
                          <span>
                            {t('reports.taskFinishedAt')}: {formatDateTime(task.finished_at, locale)}
                          </span>
                        )}
                        {task.note_count > 0 && (
                          <span>{t('reports.notesCount', { count: task.note_count })}</span>
                        )}
                      </div>
                    </div>

                    {isCompleted && task.report_id && (
                      <button
                        type="button"
                        onClick={() => {
                          setViewMode('reports')
                          void selectReport(task.report_id!)
                        }}
                        className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-[#FF2442] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#E11D38]"
                      >
                        <FileBarChart2 className="h-3.5 w-3.5" />
                        {t('reports.taskViewReport')}
                      </button>
                    )}
                  </div>

                  {/* Progress Bar */}
                  <div className="mt-3.5 flex items-center gap-3">
                    <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${
                          isFailed
                            ? 'bg-rose-500'
                            : isCompleted
                              ? 'bg-emerald-500'
                              : 'bg-[#FF2442]'
                        } ${isActive ? 'animate-pulse' : ''}`}
                        style={{ width: `${Math.max(4, Math.min(100, task.progress))}%` }}
                      />
                    </div>
                    <span className="w-10 text-right text-xs font-semibold text-slate-700 tabular-nums">
                      {task.progress}%
                    </span>
                  </div>

                  {isFailed && task.error_message && (
                    <div className="mt-3 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
                      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                      <span className="break-words">{task.error_message}</span>
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )
      ) : loading && reports.length === 0 ? (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
          <div className="h-72 animate-pulse rounded-xl bg-white lg:col-span-4" />
          <div className="h-96 animate-pulse rounded-xl bg-white lg:col-span-8" />
        </div>
      ) : reports.length === 0 ? (
        <EmptyState
          icon={FileBarChart2}
          title={t('reports.emptyTitle')}
          description={t('reports.emptyDesc')}
          action={
            <button
              type="button"
              onClick={() => setGenOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38]"
            >
              <Sparkles className="h-4 w-4" />
              {t('reports.generateFirst')}
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-12 lg:items-start">
          {/* Reports List */}
          <aside className="max-h-80 space-y-2.5 overflow-y-auto pr-0.5 lg:sticky lg:top-6 lg:col-span-4 lg:max-h-[calc(100vh-3rem)] lg:overflow-y-auto lg:pr-1">
            {reports.map((report) => {
              const active = selectedReport?.id === report.id
              return (
                <button
                  key={report.id}
                  type="button"
                  onClick={() => void selectReport(report.id)}
                  className={`w-full rounded-xl border p-4 text-left transition ${
                    active
                      ? 'border-[#FF2442] bg-[#FFF1F2]/50 shadow-sm'
                      : 'border-[#E2E8F0] bg-white hover:border-slate-300'
                  }`}
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="line-clamp-2 text-sm font-semibold text-slate-900">
                      {report.title}
                    </p>
                    <StatusBadge status={report.dispatch_status} />
                  </div>
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                    <span>{report.topic_name || t('reports.crossTopic')}</span>
                    <span className="tabular-nums">
                      {t('reports.notesCount', { count: report.note_count })}
                    </span>
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-slate-400">
                    <span>{report.llm_model || t('reports.extractiveTag')}</span>
                    <span className="tabular-nums">{formatDateTime(report.created_at, locale)}</span>
                  </div>
                </button>
              )
            })}
          </aside>

          {/* Report Detail Panel */}
          <section ref={detailSectionRef} className="scroll-mt-16 rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-6 lg:col-span-8">
            {detailLoading && (
              <div className="mb-4 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                <div className="h-full w-1/3 animate-pulse rounded-full bg-[#FF2442]" />
              </div>
            )}

            {selectedReport ? (
              <div className="space-y-6">
                {/* Report Header */}
                <div className="flex flex-col gap-4 border-b border-slate-100 pb-5 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <StatusBadge status={selectedReport.dispatch_status} size="md" />
                      {structured.overall_sentiment && (
                        <StatusBadge
                          status={String(structured.overall_sentiment)}
                          label={`${t('reports.sentimentPrefix')}: ${String(structured.overall_sentiment)}`}
                        />
                      )}
                    </div>
                    <h2 className="mt-2.5 break-words text-lg font-bold text-[#0F172A] sm:text-xl">
                      {selectedReport.title}
                    </h2>
                    <p className="mt-1 text-xs text-slate-500 tabular-nums">
                      {t('reports.windowLabel')}: {formatDateTime(selectedReport.period_start, locale)} –{' '}
                      {formatDateTime(selectedReport.period_end, locale)} ·{' '}
                      {t('reports.notesIncluded', { count: selectedReport.note_count })}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setShowMarkdown((v) => !v)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                    >
                      <FileText className="h-3.5 w-3.5" />
                      {showMarkdown ? t('reports.viewStructured') : t('reports.viewMarkdown')}
                    </button>
                    <button
                      type="button"
                      onClick={openDispatchModal}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#E11D38]"
                    >
                      <Send className="h-3.5 w-3.5" />
                      {t('reports.dispatchNow')}
                    </button>
                  </div>
                </div>

                {showMarkdown ? (
                  <div className="overflow-x-auto rounded-xl border border-slate-200 bg-slate-50 p-4">
                    <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-relaxed text-slate-800">
                      {selectedReport.summary_markdown}
                    </pre>
                  </div>
                ) : (
                  <>
                    {analysisMeta && (
                      <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-[11px] text-slate-600 tabular-nums">
                        <span className="font-semibold text-slate-700">
                          {t('reports.analysisMetaTitle')}
                        </span>
                        <span>
                          {t('reports.analysisMetaImages', {
                            count: analysisMeta.images_sent_count ?? 0,
                            notes: analysisMeta.notes_with_images_count ?? 0,
                            mb: ((analysisMeta.images_total_bytes ?? 0) / (1024 * 1024)).toFixed(2),
                          })}
                        </span>
                        {analysisMeta.llm_usage && (
                          <span className="rounded bg-white px-2 py-0.5 font-medium text-slate-700 shadow-sm">
                            {t('reports.analysisMetaTokens', {
                              prompt: analysisMeta.llm_usage.prompt_tokens ?? 0,
                              completion: analysisMeta.llm_usage.completion_tokens ?? 0,
                              total: analysisMeta.llm_usage.total_tokens ?? 0,
                            })}
                          </span>
                        )}
                        {analysisMeta.degraded_text_only && (
                          <span className="rounded bg-amber-100 px-2 py-0.5 font-medium text-amber-800">
                            {t('reports.degradedTextOnlyBadge')}
                          </span>
                        )}
                      </div>
                    )}

                    {/* Executive Summary */}
                    {structured.executive_summary && (
                      <div className="rounded-xl border border-[#FFE4E6] bg-[#FFF1F2]/40 p-4">
                        <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#BE123C]">
                          <Sparkles className="h-3.5 w-3.5" />
                          {t('reports.execSummary')}
                        </h3>
                        <p className="mt-2 text-sm leading-relaxed text-slate-800">
                          {String(structured.executive_summary)}
                        </p>
                      </div>
                    )}

                    {/* Key Insights */}
                    {keyInsights.length > 0 && (
                      <div>
                        <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                          <Lightbulb className="h-4 w-4 text-amber-500" />
                          {t('reports.keyInsights')}
                        </h3>
                        <ul className="mt-2.5 space-y-2">
                          {keyInsights.map((insight, idx) => (
                            <li
                              key={idx}
                              className="flex items-start gap-2.5 rounded-lg border border-slate-100 bg-slate-50/70 p-3 text-sm text-slate-700"
                            >
                              <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-white text-[11px] font-bold text-slate-700 shadow-sm tabular-nums">
                                {idx + 1}
                              </span>
                              <span>{String(insight)}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {/* User-Interest Highlights */}
                    <div>
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                        {t('reports.highlights')} ({highlights.length})
                      </h3>
                      {highlights.length > 0 ? (
                        <div className="mt-2.5 space-y-3">
                          {highlights.map((item, idx) => (
                            <div
                              key={`${item.note_id}-${idx}`}
                              className="rounded-xl border border-slate-200 bg-white p-4"
                            >
                              <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                                <div className="min-w-0 flex-1">
                                  {safeExternalUrl(item.note_url) ? (
                                    <a
                                      href={safeExternalUrl(item.note_url)!}
                                      target="_blank"
                                      rel="noopener noreferrer"
                                      className="inline-flex items-start gap-1.5 text-sm font-semibold text-slate-900 hover:text-[#FF2442]"
                                    >
                                      <span>{item.title}</span>
                                      <ExternalLink className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                                    </a>
                                  ) : (
                                    <p className="text-sm font-semibold text-slate-900">
                                      {item.title}
                                    </p>
                                  )}
                                </div>
                                <div className="flex shrink-0 items-center gap-2">
                                  {(item.note_id || item.note_url) && (
                                    <button
                                      type="button"
                                      onClick={() => void handlePreviewNote(item.note_id, item.note_url)}
                                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:border-[#FF2442] hover:text-[#FF2442]"
                                    >
                                      <Eye className="h-3 w-3" />
                                      {t('reports.previewInApp')}
                                    </button>
                                  )}
                                  <StatusBadge status={item.sentiment || 'neutral'} />
                                  {typeof item.relevance_score === 'number' && (
                                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700 tabular-nums">
                                      {Math.round(item.relevance_score * 100)}% {t('reports.fitSuffix')}
                                    </span>
                                  )}
                                </div>
                              </div>
                              <p className="mt-1.5 text-xs leading-relaxed text-slate-600">
                                {item.why_relevant}
                              </p>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <div className="mt-2.5 rounded-xl border border-dashed border-slate-200 bg-slate-50/70 p-4 text-xs text-slate-500">
                          {t('reports.noHighlights')}
                        </div>
                      )}
                    </div>

                    {/* Recommended Actions */}
                    {recommendedActions.length > 0 && (
                      <div>
                        <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
                          <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                          {t('reports.actions')}
                        </h3>
                        <ul className="mt-2 space-y-1.5 text-sm text-slate-700">
                          {recommendedActions.map((act, i) => (
                            <li key={i} className="flex items-start gap-2">
                              <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
                              <span>{String(act)}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}
                  </>
                )}

                {/* Dispatch Log */}
                <div className="border-t border-slate-100 pt-5">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    {t('reports.dispatchLog', { count: selectedReport.dispatch_log.length })}
                  </h3>
                  {selectedReport.dispatch_log.length > 0 ? (
                    <div className="mt-2.5 space-y-2">
                      {selectedReport.dispatch_log.map((entry, idx) => (
                        <div
                          key={idx}
                          className="overflow-x-auto whitespace-pre-wrap break-all rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-[11px] text-slate-700"
                        >
                          {JSON.stringify(entry)}
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="mt-1.5 text-xs text-slate-500">{t('reports.notDispatched')}</p>
                  )}
                </div>
              </div>
            ) : null}
          </section>
        </div>
      )}

      {/* Generate Report Modal */}
      <Modal
        open={genOpen}
        onClose={() => setGenOpen(false)}
        title={t('reports.modalGenTitle')}
      >
        <form onSubmit={handleGenerate} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('reports.topicScope')}
              </label>
              <Select
                ariaLabel={t('reports.topicScope')}
                value={genTopicId}
                onChange={setGenTopicId}
                className="mt-1 w-full"
                options={[
                  { value: '', label: t('reports.crossTopicAll') },
                  ...topics.map((tp) => ({ value: String(tp.id), label: tp.name })),
                ]}
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('reports.lookbackDays')}
              </label>
              <input
                type="number"
                min={1}
                max={90}
                value={genDays}
                onChange={(e) => setGenDays(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
              />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between gap-2">
              <label className="block text-xs font-semibold text-slate-700">
                {t('reports.customOverrideLabel')}
              </label>
              <Link
                to="/settings?tab=prompts"
                onClick={() => setGenOpen(false)}
                className="text-[11px] font-semibold text-[#FF2442] hover:underline"
              >
                {t('reports.customOverrideLink')}
              </Link>
            </div>
            <textarea
              rows={2}
              value={genPromptOverride}
              onChange={(e) => setGenPromptOverride(e.target.value)}
              placeholder={t('reports.customOverridePlaceholder')}
              className="mt-1 w-full rounded-lg border border-slate-300 p-2.5 text-xs focus:border-[#FF2442] focus:outline-none"
            />
          </div>

          <div className="space-y-2">
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={genIncludeImages}
                onChange={(e) => setGenIncludeImages(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
              />
              {t('reports.includeImages')}
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={genIncludeComments}
                onChange={(e) => setGenIncludeComments(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
              />
              {t('reports.includeComments')}
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={genIncludeReported}
                onChange={(e) => setGenIncludeReported(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
              />
              {t('reports.includeReported')}
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={genExtractiveFallback}
                onChange={(e) => setGenExtractiveFallback(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
              />
              {t('reports.extractiveFallback')}
            </label>
            <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
              <input
                type="checkbox"
                checked={genDryRun}
                onChange={(e) => setGenDryRun(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
              />
              {t('reports.dryRun')}
            </label>
          </div>

          {channels.length > 0 && (
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('reports.dispatchChannelsOpt')}
              </label>
              <div className="mt-1.5 space-y-1.5 rounded-lg border border-slate-200 p-2.5">
                {channels.map((ch) => (
                  <label key={ch.id} className="flex items-center gap-2 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={genChannelIds.includes(ch.id)}
                      onChange={() => toggleChannel(setGenChannelIds, ch.id)}
                      className="h-3.5 w-3.5 rounded border-slate-300 text-[#FF2442]"
                    />
                    <span>
                      {ch.name} ({ch.channel_type})
                    </span>
                  </label>
                ))}
              </div>
            </div>
          )}

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setGenOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              disabled={generating}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              {generating ? t('reports.generating') : t('reports.generateBtn')}
            </button>
          </div>
        </form>
      </Modal>

      {/* Dispatch Modal */}
      <Modal
        open={dispatchOpen}
        onClose={() => setDispatchOpen(false)}
        title={t('reports.modalDispatchTitle')}
        subtitle={selectedReport?.title}
      >
        <form onSubmit={handleDispatch} className="space-y-4">
          {channels.length === 0 ? (
            <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
              {t('reports.noChannelsWarn')}
            </p>
          ) : (
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('reports.targetChannels')}
              </label>
              <div className="mt-2 space-y-2 rounded-lg border border-slate-200 p-3">
                {channels.map((ch) => (
                  <label key={ch.id} className="flex items-center justify-between gap-2 text-xs">
                    <span className="flex items-center gap-2 font-medium text-slate-800">
                      <input
                        type="checkbox"
                        checked={dispatchChannelIds.includes(ch.id)}
                        onChange={() => toggleChannel(setDispatchChannelIds, ch.id)}
                        className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
                      />
                      {ch.name}
                    </span>
                    <StatusBadge status={ch.enabled} />
                  </label>
                ))}
              </div>
              {cannotDispatch ? (
                <p className="mt-2 rounded-lg border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-800">
                  {t('reports.noEnabledWarn')}
                </p>
              ) : (
                <p className="mt-2 text-xs text-slate-500">
                  {t('reports.defaultAllEnabled', { count: enabledChannels.length })}
                </p>
              )}
            </div>
          )}

          <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={dispatchDryRun}
              onChange={(e) => setDispatchDryRun(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
            />
            {t('reports.dispatchDryRunLabel')}
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setDispatchOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              disabled={dispatching || cannotDispatch}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              {dispatching
                ? t('reports.dispatching')
                : dispatchDryRun
                  ? t('reports.runDryDispatch')
                  : t('reports.sendLive')}
            </button>
          </div>
        </form>
      </Modal>

      <NoteDetailDrawer
        noteId={previewNoteId}
        onClose={() => setPreviewNoteId(null)}
      />
    </div>
  )
}
