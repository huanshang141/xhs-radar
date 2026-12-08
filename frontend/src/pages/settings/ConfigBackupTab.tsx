import React, { useRef, useState } from 'react'
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Download,
  Eye,
  ShieldCheck,
  Sparkles,
  Upload,
} from 'lucide-react'
import { api, getErrorMessage } from '../../api/client'
import { Select } from '../../components/Select'
import { useToast } from '../../components/ToastContext'
import { useI18n } from '../../i18n/I18nContext'
import type { TranslationKey } from '../../i18n/zh-CN'
import type {
  ConfigBundle,
  ConfigImportResultOut,
  ConfigSectionName,
} from '../../types/api'

/* ==================== TAB 7: CONFIG IMPORT / EXPORT ==================== */
const ALL_BACKUP_SECTIONS: Array<{ id: ConfigSectionName; labelKey: TranslationKey }> = [
  { id: 'topics', labelKey: 'backup.sectionTopics' },
  { id: 'schedules', labelKey: 'backup.sectionSchedules' },
  { id: 'prompts', labelKey: 'backup.sectionPrompts' },
  { id: 'risk_control', labelKey: 'backup.sectionRisk' },
  { id: 'app_settings', labelKey: 'backup.sectionApp' },
]

export function ConfigBackupTab() {
  const { t } = useI18n()
  const { pushToast } = useToast()
  const fileInputRef = useRef<HTMLInputElement | null>(null)

  const [exportSections, setExportSections] = useState<ConfigSectionName[]>([
    'topics',
    'schedules',
    'prompts',
    'risk_control',
    'app_settings',
  ])
  const [importSections, setImportSections] = useState<ConfigSectionName[]>([
    'topics',
    'schedules',
    'prompts',
    'risk_control',
    'app_settings',
  ])
  const [rawJson, setRawJson] = useState('')
  const [conflictStrategy, setConflictStrategy] = useState<'merge_skip' | 'merge_overwrite'>(
    'merge_skip',
  )
  const [exporting, setExporting] = useState(false)
  const [importing, setImporting] = useState(false)
  const [result, setResult] = useState<ConfigImportResultOut | null>(null)

  const toggleSection = (
    setList: React.Dispatch<React.SetStateAction<ConfigSectionName[]>>,
    sec: ConfigSectionName,
  ) => {
    setList((prev) => (prev.includes(sec) ? prev.filter((item) => item !== sec) : [...prev, sec]))
  }

  const handleDownloadExport = async () => {
    if (exportSections.length === 0) return
    setExporting(true)
    try {
      const bundle = await api.exportConfig(exportSections)
      const jsonText = JSON.stringify(bundle, null, 2)
      setRawJson(jsonText)
      const blob = new Blob([jsonText], { type: 'application/json;charset=utf-8' })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      const stamp = new Date().toISOString().slice(0, 10)
      a.href = url
      a.download = `xhs-radar-config-${stamp}.json`
      a.click()
      URL.revokeObjectURL(url)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setExporting(false)
    }
  }

  const handleCopyExport = async () => {
    if (exportSections.length === 0) return
    setExporting(true)
    try {
      const bundle = await api.exportConfig(exportSections)
      const jsonText = JSON.stringify(bundle, null, 2)
      setRawJson(jsonText)
      await navigator.clipboard.writeText(jsonText)
      pushToast({ title: t('backup.toastCopied'), variant: 'success' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setExporting(false)
    }
  }

  const handleLoadStarter = async () => {
    setExporting(true)
    try {
      const bundle = await api.exportStarterConfig()
      setRawJson(JSON.stringify(bundle, null, 2))
      setResult(null)
      pushToast({ title: t('backup.toastStarterLoaded'), variant: 'success' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setExporting(false)
    }
  }

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    try {
      const text = await file.text()
      setRawJson(text)
      setResult(null)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
    e.target.value = ''
  }

  const runImport = async (dryRun: boolean) => {
    let parsed: ConfigBundle
    try {
      parsed = JSON.parse(rawJson) as ConfigBundle
    } catch {
      pushToast({ title: t('backup.toastInvalidJson'), variant: 'error' })
      return
    }
    setImporting(true)
    try {
      const res = await api.importConfig({
        bundle: parsed,
        conflict_strategy: conflictStrategy,
        sections: importSections,
        dry_run: dryRun,
      })
      setResult(res)
      pushToast({
        title: dryRun ? t('backup.toastDryOk') : t('backup.toastImportOk'),
        variant: 'success',
      })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setImporting(false)
    }
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-base font-semibold text-slate-900">{t('backup.title')}</h2>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl border border-sky-200 bg-sky-50/70 p-3.5 text-xs text-sky-900">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-sky-700" />
        <p>{t('backup.securityNotice')}</p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Export & Starter */}
        <section className="space-y-4 rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">{t('backup.exportTitle')}</h3>
          </div>

          <div className="space-y-2">
            {ALL_BACKUP_SECTIONS.map((sec) => (
              <label key={sec.id} className="flex items-center gap-2 text-xs text-slate-700">
                <input
                  type="checkbox"
                  checked={exportSections.includes(sec.id)}
                  onChange={() => toggleSection(setExportSections, sec.id)}
                  className="h-4 w-4 rounded border-slate-300 text-[#FF2442] focus:ring-[#FF2442]"
                />
                {t(sec.labelKey)}
              </label>
            ))}
          </div>

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={exporting || exportSections.length === 0}
              onClick={() => void handleDownloadExport()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F172A] px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Download className="h-3.5 w-3.5" />
              {t('backup.downloadBtn')}
            </button>
            <button
              type="button"
              disabled={exporting || exportSections.length === 0}
              onClick={() => void handleCopyExport()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <Copy className="h-3.5 w-3.5" />
              {t('backup.copyBtn')}
            </button>
          </div>

          <div className="border-t border-slate-100 pt-4">
            <button
              type="button"
              disabled={exporting}
              onClick={() => void handleLoadStarter()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-[#FFF1F2] px-3.5 py-2 text-xs font-semibold text-[#BE123C] hover:bg-[#FFE4E6] disabled:opacity-50"
            >
              <Sparkles className="h-3.5 w-3.5" />
              {t('backup.loadStarterBtn')}
            </button>
            <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">
              {t('backup.starterDesc')}
            </p>
          </div>
        </section>

        {/* Import */}
        <section className="space-y-4 rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-slate-900">{t('backup.importTitle')}</h3>
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".json,application/json"
              onChange={(e) => void handleFileUpload(e)}
              className="hidden"
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              <Upload className="h-3.5 w-3.5" />
              {t('backup.uploadFile')}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('backup.conflictLabel')}
              </label>
              <Select
                ariaLabel={t('backup.conflictLabel')}
                value={conflictStrategy}
                onChange={(val) =>
                  setConflictStrategy(val as 'merge_skip' | 'merge_overwrite')
                }
                className="mt-1 w-full"
                options={[
                  { value: 'merge_skip', label: t('backup.conflictSkip') },
                  { value: 'merge_overwrite', label: t('backup.conflictOverwrite') },
                ]}
              />
            </div>
            <div className="flex flex-wrap items-end gap-x-3 gap-y-1.5">
              {ALL_BACKUP_SECTIONS.map((sec) => (
                <label key={sec.id} className="flex items-center gap-1.5 text-[11px] text-slate-700">
                  <input
                    type="checkbox"
                    checked={importSections.includes(sec.id)}
                    onChange={() => toggleSection(setImportSections, sec.id)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-[#FF2442] focus:ring-[#FF2442]"
                  />
                  {t(sec.labelKey).split(' ')[0]}
                </label>
              ))}
            </div>
          </div>

          <textarea
            rows={10}
            value={rawJson}
            onChange={(e) => {
              setRawJson(e.target.value)
              setResult(null)
            }}
            placeholder='{"schema_version": 1, "app": "xhs-radar", "topics": [...]}'
            className="w-full rounded-lg border border-slate-300 p-3 font-mono text-[11px] text-slate-800 focus:border-[#FF2442] focus:outline-none"
          />

          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              disabled={importing || !rawJson.trim() || importSections.length === 0}
              onClick={() => void runImport(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
            >
              <Eye className="h-3.5 w-3.5" />
              {t('backup.dryRunBtn')}
            </button>
            <button
              type="button"
              disabled={importing || !rawJson.trim() || importSections.length === 0}
              onClick={() => void runImport(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              <Check className="h-3.5 w-3.5" />
              {t('backup.importBtn')}
            </button>
          </div>
        </section>
      </div>

      {result && (
        <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            <h3 className="text-sm font-semibold text-slate-900">{t('backup.previewTitle')}</h3>
          </div>
          <div className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
            {result.applied_sections.map((sec) => {
              const counts = result.summary[sec] || { created: 0, updated: 0, skipped: 0 }
              return (
                <div key={sec} className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs">
                  <p className="font-semibold text-slate-800">{sec}</p>
                  <div className="mt-1.5 flex flex-wrap gap-2 text-[11px] tabular-nums">
                    <span className="text-emerald-700">
                      {t('backup.statCreated', { count: counts.created })}
                    </span>
                    <span className="text-indigo-700">
                      {t('backup.statUpdated', { count: counts.updated })}
                    </span>
                    <span className="text-slate-500">
                      {t('backup.statSkipped', { count: counts.skipped })}
                    </span>
                  </div>
                </div>
              )
            })}
          </div>
          {result.warnings.length > 0 && (
            <div className="mt-3 space-y-1 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-800">
              {result.warnings.map((w, idx) => (
                <div key={idx} className="flex items-start gap-1.5">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}
        </section>
      )}
    </div>
  )
}
