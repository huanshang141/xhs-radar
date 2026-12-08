import React, { useCallback, useEffect, useState } from 'react'
import {
  Save,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react'
import { api, getErrorMessage } from '../../api/client'
import { useToast } from '../../components/ToastContext'
import { useI18n } from '../../i18n/I18nContext'
import type {
  RiskControlSettingsOut,
  RiskControlSettingsPayload,
} from '../../types/api'
import { formatDateTime } from '../../utils/format'

/* ==================== TAB 6: CRAWL RISK CONTROL ==================== */
export function RiskControlTab() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [data, setData] = useState<RiskControlSettingsOut | null>(null)
  const [form, setForm] = useState<RiskControlSettingsPayload>({
    enabled: true,
    keyword_delay_min_sec: 8,
    keyword_delay_max_sec: 15,
    detail_delay_min_sec: 4,
    detail_delay_max_sec: 9,
    max_detail_fetches_per_run: 10,
    inter_topic_cooldown_sec: 20,
    rate_limit_cooldown_minutes: 60,
    schedule_jitter_seconds: 180,
    skip_existing_detail_fetch: true,
  })
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [clearing, setClearing] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.getRiskControlSettings()
      setData(res)
      setForm({
        enabled: res.enabled,
        keyword_delay_min_sec: res.keyword_delay_min_sec,
        keyword_delay_max_sec: res.keyword_delay_max_sec,
        detail_delay_min_sec: res.detail_delay_min_sec,
        detail_delay_max_sec: res.detail_delay_max_sec,
        max_detail_fetches_per_run: res.max_detail_fetches_per_run,
        inter_topic_cooldown_sec: res.inter_topic_cooldown_sec,
        rate_limit_cooldown_minutes: res.rate_limit_cooldown_minutes,
        schedule_jitter_seconds: res.schedule_jitter_seconds,
        skip_existing_detail_fetch: res.skip_existing_detail_fetch,
      })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [pushToast])

  useEffect(() => {
    void load()
  }, [load])

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    try {
      const updated = await api.updateRiskControlSettings(form)
      setData(updated)
      pushToast({ title: t('risk.toastSaved'), variant: 'success' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleClearCooldown = async () => {
    setClearing(true)
    try {
      const updated = await api.clearRiskControlCooldown()
      setData(updated)
      pushToast({ title: t('risk.toastCleared'), variant: 'success' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setClearing(false)
    }
  }

  if (loading && !data) {
    return <div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" />
  }

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-base font-semibold text-slate-900">{t('risk.title')}</h2>
      </div>

      {/* Cooldown Status Banner */}
      <div
        className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4 shadow-sm ${
          data?.cooldown_active
            ? 'border-amber-300 bg-amber-50'
            : 'border-emerald-200 bg-emerald-50/70'
        }`}
      >
        <div className="min-w-0 flex-1 space-y-1">
          <div className="flex items-center gap-2">
            {data?.cooldown_active ? (
              <ShieldAlert className="h-4 w-4 shrink-0 text-amber-700" />
            ) : (
              <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-700" />
            )}
            <span
              className={`text-sm font-semibold ${
                data?.cooldown_active ? 'text-amber-900' : 'text-emerald-900'
              }`}
            >
              {data?.cooldown_active ? t('risk.cooldownActive') : t('risk.cooldownNormal')}
            </span>
          </div>
          {data?.cooldown_active && data.cooldown_until && (
            <p className="text-xs text-amber-800">
              {t('risk.cooldownUntil', {
                time: formatDateTime(data.cooldown_until, locale),
                minutes: Math.max(Math.ceil(data.cooldown_remaining_seconds / 60), 1),
              })}
            </p>
          )}
          {data?.cooldown_active && data.last_trigger_reason && (
            <p className="text-xs text-amber-800">
              {t('risk.cooldownReason', { reason: data.last_trigger_reason })}
            </p>
          )}
          {!data?.cooldown_active && data?.last_trigger_reason && (
            <p className="text-xs text-slate-500">
              {data.last_trigger_at
                ? t('risk.lastTriggerRecord', {
                    time: formatDateTime(data.last_trigger_at, locale),
                    reason: data.last_trigger_reason,
                  })
                : t('risk.lastTriggerRecordNoTime', { reason: data.last_trigger_reason })}
            </p>
          )}
        </div>
        {data?.cooldown_active && (
          <button
            type="button"
            onClick={() => void handleClearCooldown()}
            disabled={clearing}
            className="shrink-0 rounded-lg border border-amber-400 bg-white px-3.5 py-2 text-xs font-semibold text-amber-900 hover:bg-amber-100 disabled:opacity-50"
          >
            {t('risk.clearCooldown')}
          </button>
        )}
      </div>

      {/* Presets */}
      {data?.presets && data.presets.length > 0 && (
        <div className="space-y-2.5">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">
            {t('risk.presetsTitle')}
          </h3>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {data.presets.map((preset) => (
              <div
                key={preset.id}
                className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div>
                  <p className="text-sm font-semibold text-slate-900">
                    {locale === 'en-US' ? preset.name_en : preset.name_zh}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-slate-500">
                    {locale === 'en-US' ? preset.description_en : preset.description_zh}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setForm(preset.settings)}
                  className="mt-3 self-start rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                >
                  {t('risk.applyPreset')}
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Parameters Form */}
      <form
        onSubmit={handleSave}
        className="space-y-5 rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
      >
        <div className="space-y-2">
          <label className="flex items-center gap-2 text-xs font-semibold text-slate-800">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => setForm((p) => ({ ...p, enabled: e.target.checked }))}
              className="h-4 w-4 rounded border-slate-300 text-[#FF2442] focus:ring-[#FF2442]"
            />
            {t('risk.fieldEnabled')}
          </label>
          <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={form.skip_existing_detail_fetch}
              onChange={(e) =>
                setForm((p) => ({ ...p, skip_existing_detail_fetch: e.target.checked }))
              }
              className="h-4 w-4 rounded border-slate-300 text-[#FF2442] focus:ring-[#FF2442]"
            />
            {t('risk.fieldSkipExisting')}
          </label>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldKwMin')}
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={120}
              value={form.keyword_delay_min_sec}
              onChange={(e) =>
                setForm((p) => ({ ...p, keyword_delay_min_sec: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldKwMax')}
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={180}
              value={form.keyword_delay_max_sec}
              onChange={(e) =>
                setForm((p) => ({ ...p, keyword_delay_max_sec: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldDetMin')}
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={120}
              value={form.detail_delay_min_sec}
              onChange={(e) =>
                setForm((p) => ({ ...p, detail_delay_min_sec: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldDetMax')}
            </label>
            <input
              type="number"
              step="0.5"
              min={0}
              max={180}
              value={form.detail_delay_max_sec}
              onChange={(e) =>
                setForm((p) => ({ ...p, detail_delay_max_sec: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldMaxDetail')}
            </label>
            <input
              type="number"
              min={1}
              max={100}
              value={form.max_detail_fetches_per_run}
              onChange={(e) =>
                setForm((p) => ({ ...p, max_detail_fetches_per_run: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldInterTopic')}
            </label>
            <input
              type="number"
              step="1"
              min={0}
              max={600}
              value={form.inter_topic_cooldown_sec}
              onChange={(e) =>
                setForm((p) => ({ ...p, inter_topic_cooldown_sec: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldCooldownMin')}
            </label>
            <input
              type="number"
              min={5}
              max={1440}
              value={form.rate_limit_cooldown_minutes}
              onChange={(e) =>
                setForm((p) => ({ ...p, rate_limit_cooldown_minutes: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('risk.fieldJitterSec')}
            </label>
            <input
              type="number"
              min={0}
              max={3600}
              value={form.schedule_jitter_seconds}
              onChange={(e) =>
                setForm((p) => ({ ...p, schedule_jitter_seconds: Number(e.target.value) }))
              }
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
            />
          </div>
        </div>

        <div className="flex justify-end border-t border-slate-100 pt-4">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? t('common.saving') : t('risk.saveBtn')}
          </button>
        </div>
      </form>
    </div>
  )
}

