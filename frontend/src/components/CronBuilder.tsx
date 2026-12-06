import { useEffect, useState } from 'react'
import { CalendarClock, Clock, Sparkles } from 'lucide-react'
import { api } from '../api/client'
import { useI18n } from '../i18n/I18nContext'
import type { CronPreviewResponse } from '../types/api'
import { Select } from './Select'

interface CronBuilderProps {
  value: string
  timezone: string
  onChange: (cronExpr: string) => void
  onTimezoneChange: (tz: string) => void
}

type BuilderMode = 'hourly' | 'daily' | 'weekly' | 'monthly' | 'custom'

const WEEKDAYS = [
  { val: '1', zh: '一', en: 'Mon' },
  { val: '2', zh: '二', en: 'Tue' },
  { val: '3', zh: '三', en: 'Wed' },
  { val: '4', zh: '四', en: 'Thu' },
  { val: '5', zh: '五', en: 'Fri' },
  { val: '6', zh: '六', en: 'Sat' },
  { val: '0', zh: '日', en: 'Sun' },
]

const TIMEZONES = [
  { val: 'Asia/Shanghai', label: 'Asia/Shanghai (北京时间 UTC+8)' },
  { val: 'UTC', label: 'UTC (世界协调时)' },
  { val: 'Asia/Tokyo', label: 'Asia/Tokyo (东京 UTC+9)' },
  { val: 'America/New_York', label: 'America/New_York (美东)' },
]

export function CronBuilder({
  value,
  timezone,
  onChange,
  onTimezoneChange,
}: CronBuilderProps) {
  const { locale, t } = useI18n()
  const [mode, setMode] = useState<BuilderMode>('daily')
  const [everyHours, setEveryHours] = useState(6)
  const [minute, setMinute] = useState(0)
  const [hour, setHour] = useState(9)
  const [weekdays, setWeekdays] = useState<string[]>(['1', '3', '5'])
  const [dayOfMonth, setDayOfMonth] = useState(1)
  const [preview, setPreview] = useState<CronPreviewResponse | null>(null)

  const presets = [
    { label: t('cron.presetDaily9'), expr: '0 9 * * *', mode: 'daily' as const },
    { label: t('cron.presetTwiceDay'), expr: '0 9,21 * * *', mode: 'custom' as const },
    { label: t('cron.presetEvery6h'), expr: '0 */6 * * *', mode: 'hourly' as const },
    { label: t('cron.presetWorkdays'), expr: '30 8 * * 1-5', mode: 'weekly' as const },
    { label: t('cron.presetWeeklyMon'), expr: '0 9 * * 1', mode: 'weekly' as const },
    { label: t('cron.presetMonthly1'), expr: '0 9 1 * *', mode: 'monthly' as const },
  ]

  useEffect(() => {
    let active = true
    const expr = (value || '').trim()
    if (!expr) {
      setPreview(null)
      return
    }
    const timer = window.setTimeout(() => {
      api
        .previewCron({ cron_expr: expr, timezone, count: 3 })
        .then((res) => {
          if (active) setPreview(res)
        })
        .catch(() => {})
    }, 180)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [value, timezone])

  const applyModeFields = (
    nextMode: BuilderMode,
    opts?: {
      hStep?: number
      m?: number
      h?: number
      dows?: string[]
      dom?: number
    },
  ) => {
    const hStep = opts?.hStep ?? everyHours
    const m = opts?.m ?? minute
    const h = opts?.h ?? hour
    const dows = opts?.dows ?? weekdays
    const dom = opts?.dom ?? dayOfMonth

    if (nextMode === 'hourly') {
      onChange(`${m} */${Math.max(1, Math.min(23, hStep))} * * *`)
    } else if (nextMode === 'daily') {
      onChange(`${m} ${h} * * *`)
    } else if (nextMode === 'weekly') {
      const dowPart = dows.length > 0 ? dows.join(',') : '1'
      onChange(`${m} ${h} * * ${dowPart}`)
    } else if (nextMode === 'monthly') {
      onChange(`${m} ${h} ${Math.max(1, Math.min(28, dom))} * *`)
    }
  }

  const toggleWeekday = (w: string) => {
    const next = weekdays.includes(w)
      ? weekdays.filter((x) => x !== w)
      : [...weekdays, w]
    const safe = next.length > 0 ? next : [w]
    setWeekdays(safe)
    applyModeFields('weekly', { dows: safe })
  }

  return (
    <div className="space-y-4 border-t border-slate-100 pt-4">
      {/* Quick Presets */}
      <div>
        <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
          <Sparkles className="h-3.5 w-3.5 text-[#FF2442]" />
          {t('cron.presets')}
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {presets.map((p) => (
            <button
              key={p.expr}
              type="button"
              onClick={() => {
                setMode(p.mode)
                onChange(p.expr)
              }}
              className={`rounded-full border px-3 py-1.5 text-xs font-medium transition sm:py-1 ${
                value === p.expr
                  ? 'border-[#FF2442]/40 bg-[#FFF1F2] font-semibold text-[#BE123C]'
                  : 'border-slate-200 bg-white text-slate-600 hover:border-slate-300 hover:bg-slate-50'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
      </div>

      {/* Mode Switcher & Timezone */}
      <div className="flex flex-col gap-2.5 pt-1 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
        <div className="flex w-full flex-wrap rounded-xl border border-slate-200/80 bg-slate-100/80 p-1 sm:inline-flex sm:w-auto">
          {(
            [
              ['hourly', t('cron.modeHourly')],
              ['daily', t('cron.modeDaily')],
              ['weekly', t('cron.modeWeekly')],
              ['monthly', t('cron.modeMonthly')],
              ['custom', t('cron.modeCustom')],
            ] as Array<[BuilderMode, string]>
          ).map(([mId, mLabel]) => (
            <button
              key={mId}
              type="button"
              onClick={() => {
                setMode(mId)
                if (mId !== 'custom') applyModeFields(mId)
              }}
              className={`flex-1 rounded-lg px-2.5 py-1.5 text-center text-xs font-semibold transition sm:flex-none sm:py-1 ${
                mode === mId
                  ? 'bg-white text-[#0F172A] shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {mLabel}
            </button>
          ))}
        </div>

        <Select
          ariaLabel={t('cron.timezone')}
          value={timezone}
          onChange={onTimezoneChange}
          size="sm"
          className="w-full sm:w-auto sm:min-w-[210px]"
          options={TIMEZONES.map((tz) => ({ value: tz.val, label: tz.label }))}
        />
      </div>

      {/* Visual Controls per Mode */}
      {mode === 'hourly' && (
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-[11px] font-medium text-slate-600">
              {t('cron.everyNHours')}
            </label>
            <input
              type="number"
              min={1}
              max={23}
              value={everyHours}
              onChange={(e) => {
                const v = Math.max(1, Math.min(23, Number(e.target.value) || 1))
                setEveryHours(v)
                applyModeFields('hourly', { hStep: v })
              }}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-slate-600">
              {t('cron.atMinute')}
            </label>
            <input
              type="number"
              min={0}
              max={59}
              value={minute}
              onChange={(e) => {
                const v = Math.max(0, Math.min(59, Number(e.target.value) || 0))
                setMinute(v)
                applyModeFields('hourly', { m: v })
              }}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
            />
          </div>
        </div>
      )}

      {(mode === 'daily' || mode === 'weekly' || mode === 'monthly') && (
        <div className="space-y-3">
          {mode === 'weekly' && (
            <div>
              <label className="block text-[11px] font-medium text-slate-600">
                {t('cron.weekdays')}
              </label>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {WEEKDAYS.map((w) => {
                  const selected = weekdays.includes(w.val)
                  return (
                    <button
                      key={w.val}
                      type="button"
                      onClick={() => toggleWeekday(w.val)}
                      className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition sm:px-2.5 sm:py-1 ${
                        selected
                          ? 'border-[#FF2442] bg-[#FF2442] text-white'
                          : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                      }`}
                    >
                      {locale === 'zh-CN' ? w.zh : w.en}
                    </button>
                  )
                })}
              </div>
            </div>
          )}

          {mode === 'monthly' && (
            <div>
              <label className="block text-[11px] font-medium text-slate-600">
                {t('cron.dayOfMonth')}
              </label>
              <input
                type="number"
                min={1}
                max={28}
                value={dayOfMonth}
                onChange={(e) => {
                  const v = Math.max(1, Math.min(28, Number(e.target.value) || 1))
                  setDayOfMonth(v)
                  applyModeFields('monthly', { dom: v })
                }}
                className="mt-1 w-28 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
              />
            </div>
          )}

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-medium text-slate-600">
                {t('cron.atHour')}
              </label>
              <input
                type="number"
                min={0}
                max={23}
                value={hour}
                onChange={(e) => {
                  const v = Math.max(0, Math.min(23, Number(e.target.value) || 0))
                  setHour(v)
                  applyModeFields(mode, { h: v })
                }}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
              />
            </div>
            <div>
              <label className="block text-[11px] font-medium text-slate-600">
                {t('cron.atMinute')}
              </label>
              <input
                type="number"
                min={0}
                max={59}
                value={minute}
                onChange={(e) => {
                  const v = Math.max(0, Math.min(59, Number(e.target.value) || 0))
                  setMinute(v)
                  applyModeFields(mode, { m: v })
                }}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs tabular-nums"
              />
            </div>
          </div>
        </div>
      )}

      {/* Raw Cron Expression Input (always visible for transparency & fine tuning) */}
      <div>
        <label className="block text-xs font-semibold text-slate-700">
          {t('cron.rawExpr')}
        </label>
        <input
          type="text"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="0 9 * * *"
          className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 font-mono text-sm text-slate-800"
        />
      </div>

      {/* Live Human-Readable Summary & Next 3 Runs */}
      {preview && (
        <div
          className={`rounded-xl border border-slate-200/90 bg-slate-50/70 p-3.5 text-xs ${
            preview.valid
              ? 'border-l-[3px] border-l-emerald-500 text-slate-800'
              : 'border-l-[3px] border-l-rose-500 text-rose-800'
          }`}
        >
          <div className="flex items-center gap-2 font-semibold">
            <CalendarClock
              className={`h-4 w-4 shrink-0 ${
                preview.valid ? 'text-emerald-600' : 'text-rose-600'
              }`}
            />
            <span>
              {t('cron.humanPreview')}:{' '}
              {locale === 'zh-CN' ? preview.description_zh : preview.description_en}
            </span>
          </div>
          {preview.valid && preview.next_runs.length > 0 && (
            <div className="mt-2 space-y-1.5 text-[11px] text-slate-600">
              <p className="font-medium">{t('cron.nextRuns')}:</p>
              <div className="flex flex-wrap gap-2">
                {preview.next_runs.map((ts) => (
                  <span
                    key={ts}
                    className="inline-flex items-center gap-1 rounded-md border border-slate-200/80 bg-white px-2.5 py-1 font-mono text-[11px] text-slate-700"
                  >
                    <Clock className="h-3 w-3 text-slate-400" />
                    {ts}
                  </span>
                ))}
              </div>
            </div>
          )}
          {!preview.valid && preview.error && (
            <p className="mt-1 text-[11px] text-rose-700">{preview.error}</p>
          )}
        </div>
      )}
    </div>
  )
}
