import React, { useCallback, useEffect, useState } from 'react'
import {
  Eye,
  History,
  RotateCcw,
  Save,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { api, getErrorMessage } from '../../api/client'
import { Modal } from '../../components/Modal'
import { StatusBadge } from '../../components/StatusBadge'
import { useToast } from '../../components/ToastContext'
import { useI18n } from '../../i18n/I18nContext'
import type {
  PromptPresetOut,
  PromptPreviewResponse,
  PromptSettingsOut,
  PromptVersionOut,
  TopicOut,
} from '../../types/api'
import { formatDateTime } from '../../utils/format'

/* ==================== TAB 3: PROMPT CONFIGURATION ==================== */
export function PromptsTab() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [data, setData] = useState<PromptSettingsOut | null>(null)
  const [topics, setTopics] = useState<TopicOut[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [systemPrompt, setSystemPrompt] = useState('')
  const [userTemplate, setUserTemplate] = useState('')
  const [verName, setVerName] = useState('')
  const [verNote, setVerNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [switchingId, setSwitchingId] = useState<number | null>(null)

  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewTopicId, setPreviewTopicId] = useState<string>('')
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewResult, setPreviewResult] = useState<PromptPreviewResponse | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const [promptRes, topicsRes] = await Promise.all([
        api.getPromptSettings(),
        api.listTopics().catch(() => [] as TopicOut[]),
      ])
      setData(promptRes)
      setSystemPrompt(promptRes.system_prompt)
      setUserTemplate(promptRes.user_prompt_template)
      setTopics(topicsRes)
    } catch (err) {
      const msg = getErrorMessage(err)
      setLoadError(msg)
      pushToast({ title: t('prompts.loadError'), message: msg, variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [pushToast, t])

  useEffect(() => {
    void load()
  }, [load])

  const applyPreset = (preset: PromptPresetOut) => {
    setSystemPrompt(preset.system_prompt)
    setUserTemplate(preset.user_prompt_template)
    pushToast({
      title: t('prompts.toastPreset', {
        name: locale === 'zh-CN' ? preset.name_zh : preset.name_en,
      }),
      variant: 'info',
    })
  }

  const insertVariable = (varName: string) => {
    const token = `{{${varName}}}`
    setUserTemplate((prev) => (prev.endsWith('\n') || prev === '' ? `${prev}${token}` : `${prev} ${token}`))
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!systemPrompt.trim() || !userTemplate.trim()) {
      pushToast({ title: t('prompts.toastEmpty'), variant: 'error' })
      return
    }
    setSaving(true)
    try {
      const updated = await api.updatePromptSettings({
        system_prompt: systemPrompt.trim(),
        user_prompt_template: userTemplate.trim(),
        name: verName.trim() || null,
        change_note: verNote.trim() || null,
      })
      setData(updated)
      setSystemPrompt(updated.system_prompt)
      setUserTemplate(updated.user_prompt_template)
      setVerName('')
      setVerNote('')
      pushToast({ title: t('prompts.toastSaved'), message: t('prompts.toastSavedMsg'), variant: 'success' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleActivateVersion = async (v: PromptVersionOut) => {
    setSwitchingId(v.id)
    try {
      const updated = await api.activatePromptVersion(v.id)
      setData(updated)
      setSystemPrompt(updated.system_prompt)
      setUserTemplate(updated.user_prompt_template)
      pushToast({
        title: t('prompts.toastActivated'),
        message: `v${v.version} · ${v.name}`,
        variant: 'success',
      })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSwitchingId(null)
    }
  }

  const handleLoadVersionToEditor = (v: PromptVersionOut) => {
    setSystemPrompt(v.system_prompt)
    setUserTemplate(v.user_prompt_template)
    setVerName(`${v.name} (微调)`)
    pushToast({ title: t('prompts.loadToEditor'), message: `v${v.version} · ${v.name}`, variant: 'info' })
  }

  const handleDeleteVersion = async (v: PromptVersionOut) => {
    try {
      await api.deletePromptVersion(v.id)
      pushToast({ title: t('prompts.toastDeleted'), message: `v${v.version} · ${v.name}`, variant: 'info' })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const handleReset = async () => {
    setResetting(true)
    try {
      const resetRes = await api.resetPromptSettings()
      setData(resetRes)
      setSystemPrompt(resetRes.system_prompt)
      setUserTemplate(resetRes.user_prompt_template)
      pushToast({ title: t('prompts.toastReset'), variant: 'info' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setResetting(false)
    }
  }

  const runPreview = async (overrideTopicId?: string) => {
    const targetTid = overrideTopicId ?? previewTopicId
    setPreviewOpen(true)
    setPreviewLoading(true)
    try {
      const res = await api.previewPrompt({
        system_prompt: systemPrompt,
        user_prompt_template: userTemplate,
        topic_id: targetTid ? Number(targetTid) : null,
        days: 7,
      })
      setPreviewResult(res)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setPreviewLoading(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-slate-900">{t('prompts.title')}</h2>
            {data && (
              <>
                <StatusBadge
                  status={data.is_custom ? 'active' : 'neutral'}
                  label={t('prompts.activeBadge', {
                    ver: data.active_version,
                    name: data.active_version_name,
                  })}
                />
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                  {t('prompts.persistedBadge')}
                </span>
              </>
            )}
          </div>
        </div>
        {data?.updated_at && (
          <span className="text-xs text-slate-400 tabular-nums">
            {t('prompts.updatedAt')}: {formatDateTime(data.updated_at, locale)}
          </span>
        )}
      </div>

      {loadError && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700">
          <span>
            {t('prompts.loadError')}: {loadError}
          </span>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 font-semibold text-rose-700 hover:bg-rose-100"
          >
            {t('prompts.retry')}
          </button>
        </div>
      )}

      {loading && !data ? (
        <div className="h-64 animate-pulse rounded-xl bg-white" />
      ) : (
        <form onSubmit={handleSave} className="space-y-5">
          {/* Quick Presets */}
          {data && data.presets.length > 0 && (
            <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                <Sparkles className="h-3.5 w-3.5 text-[#FF2442]" />
                {t('prompts.presetsTitle')}
              </p>
              <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                {data.presets.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => applyPreset(preset)}
                    className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-left transition hover:border-[#FF2442] hover:bg-[#FFF1F2]/40"
                  >
                    <p className="text-xs font-semibold text-slate-900">
                      {locale === 'zh-CN' ? preset.name_zh : preset.name_en}
                    </p>
                    <p className="mt-1 line-clamp-2 text-[11px] text-slate-500">
                      {locale === 'zh-CN' ? preset.description_zh : preset.description_en}
                    </p>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* System Prompt */}
          <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
            <label htmlFor="system-prompt-editor" className="block text-sm font-semibold text-slate-900">
              {t('prompts.systemLabel')}
            </label>
            <p className="mt-0.5 text-xs text-slate-500">{t('prompts.systemHint')}</p>
            <textarea
              id="system-prompt-editor"
              rows={9}
              required
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
              className="mt-3 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs leading-relaxed text-slate-800 focus:border-[#FF2442] focus:outline-none focus:ring-1 focus:ring-[#FF2442]"
            />
          </div>

          {/* User Prompt Template + Variable Chips */}
          <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
            <label htmlFor="user-prompt-editor" className="block text-sm font-semibold text-slate-900">
              {t('prompts.userLabel')}
            </label>
            <p className="mt-0.5 text-xs text-slate-500">{t('prompts.userHint')}</p>

            {data && (
              <div className="mt-2.5 flex flex-wrap gap-2">
                {data.variables.map((v) => (
                  <button
                    key={v.name}
                    type="button"
                    onClick={() => insertVariable(v.name)}
                    title={locale === 'zh-CN' ? v.description_zh : v.description_en}
                    className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 sm:py-1"
                  >
                    <span className="font-mono text-[11px]">{`{{${v.name}}}`}</span>
                    <span className="text-[11px] text-indigo-500">
                      {locale === 'zh-CN' ? v.label_zh : v.label_en}
                    </span>
                  </button>
                ))}
              </div>
            )}

            <textarea
              id="user-prompt-editor"
              rows={7}
              required
              value={userTemplate}
              onChange={(e) => setUserTemplate(e.target.value)}
              className="mt-3 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs leading-relaxed text-slate-800 focus:border-[#FF2442] focus:outline-none focus:ring-1 focus:ring-[#FF2442]"
            />
          </div>

          {/* Version Metadata & Action Bar */}
          <div className="space-y-4 rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  {t('prompts.verNameLabel')}
                </label>
                <input
                  type="text"
                  value={verName}
                  onChange={(e) => setVerName(e.target.value)}
                  placeholder={t('prompts.verNamePlaceholder')}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  {t('prompts.verNoteLabel')}
                </label>
                <input
                  type="text"
                  value={verNote}
                  onChange={(e) => setVerNote(e.target.value)}
                  placeholder={t('prompts.verNotePlaceholder')}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
              <div className="flex flex-wrap items-center gap-2.5">
                <button
                  type="button"
                  onClick={() => void runPreview()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <Eye className="h-3.5 w-3.5" />
                  {t('prompts.previewBtn')}
                </button>
                <button
                  type="button"
                  disabled={resetting}
                  onClick={() => void handleReset()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  {resetting ? t('prompts.resetting') : t('prompts.resetBtn')}
                </button>
              </div>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {saving ? t('common.saving') : t('prompts.saveNewVersion')}
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Version History & Rollback */}
      {data && data.versions && data.versions.length > 0 && (
        <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-[#FF2442]" />
            <h3 className="text-sm font-semibold text-slate-900">{t('prompts.historyTitle')}</h3>
          </div>

          <div className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200">
            {data.versions.map((ver) => (
              <div
                key={ver.id}
                className={`flex flex-col gap-3 px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between ${
                  ver.is_active ? 'bg-[#FFF1F2]/35' : 'bg-white'
                }`}
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-white">
                      v{ver.version}
                    </span>
                    <span className="font-semibold text-slate-900">{ver.name}</span>
                    {ver.is_active && (
                      <StatusBadge status="active" label={t('prompts.currentActive')} />
                    )}
                    <span className="text-[11px] text-slate-400 tabular-nums">
                      {formatDateTime(ver.created_at, locale)}
                    </span>
                  </div>
                  {ver.change_note && (
                    <p className="mt-1 text-slate-600">{ver.change_note}</p>
                  )}
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleLoadVersionToEditor(ver)}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 sm:py-1"
                  >
                    {t('prompts.loadToEditor')}
                  </button>
                  {!ver.is_active && (
                    <>
                      <button
                        type="button"
                        disabled={switchingId === ver.id}
                        onClick={() => void handleActivateVersion(ver)}
                        className="rounded-lg bg-[#0F172A] px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 sm:py-1"
                      >
                        {t('prompts.activateVersion')}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDeleteVersion(ver)}
                        className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 sm:p-1.5"
                        aria-label={`${t('common.delete')} v${ver.version}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Preview Modal */}
      <Modal
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title={t('prompts.previewModalTitle')}
        subtitle={
          previewResult
            ? previewResult.used_real_notes
              ? t('prompts.previewModalReal', { count: previewResult.sample_note_count })
              : t('prompts.previewModalSample', { count: previewResult.sample_note_count })
            : undefined
        }
        maxWidthClass="max-w-3xl"
      >
        <div className="space-y-4">
          {topics.length > 0 && (
            <div className="flex flex-wrap items-center gap-3">
              <label className="text-xs font-semibold text-slate-700">
                {t('prompts.previewTopicLabel')}
              </label>
              <select
                value={previewTopicId}
                onChange={(e) => {
                  const val = e.target.value
                  setPreviewTopicId(val)
                  void runPreview(val)
                }}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              >
                <option value="">{t('prompts.previewSampleOpt')}</option>
                {topics.map((tp) => (
                  <option key={tp.id} value={tp.id}>
                    {tp.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {previewLoading ? (
            <div className="h-48 animate-pulse rounded-xl bg-slate-100" />
          ) : previewResult ? (
            <div className="space-y-4">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  {t('prompts.previewSystemHeading')}
                </h3>
                <pre className="mt-1.5 max-h-56 overflow-auto whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-3.5 font-mono text-xs text-slate-800">
                  {previewResult.system_prompt}
                </pre>
              </div>
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  {t('prompts.previewUserHeading')}
                </h3>
                <pre className="mt-1.5 max-h-72 overflow-auto whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-3.5 font-mono text-xs text-slate-800">
                  {previewResult.user_prompt}
                </pre>
              </div>
            </div>
          ) : null}
        </div>
      </Modal>
    </div>
  )
}

