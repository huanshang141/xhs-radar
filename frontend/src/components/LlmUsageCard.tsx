import { useCallback, useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Coins } from 'lucide-react'
import { api } from '../api/client'
import { useI18n } from '../i18n/I18nContext'
import type { LLMUsageAnalyticsOut } from '../types/api'
import { formatNumber } from '../utils/format'

export function LlmUsageCard() {
  const { locale, t } = useI18n()
  const [days, setDays] = useState<7 | 30>(30)
  const [data, setData] = useState<LLMUsageAnalyticsOut | null>(null)
  const [loading, setLoading] = useState(true)

  const load = useCallback(async (windowDays: 7 | 30) => {
    setLoading(true)
    try {
      const res = await api.getLlmUsage(windowDays)
      setData(res)
    } catch {
      setData(null)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    void load(days)
  }, [days, load])

  return (
    <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-amber-50 text-amber-600">
            <Coins className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-slate-900">{t('overview.llmUsageTitle')}</h2>
            <p className="text-[11px] text-slate-500">{t('overview.llmUsageSubtitle')}</p>
          </div>
        </div>
        <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs font-semibold">
          {([7, 30] as const).map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setDays(d)}
              className={`rounded-md px-2.5 py-1 transition ${
                days === d
                  ? 'bg-white text-[#FF2442] shadow-sm'
                  : 'text-slate-500 hover:text-slate-900'
              }`}
            >
              {t('overview.daysLabel', { days: d })}
            </button>
          ))}
        </div>
      </div>

      {loading && !data ? (
        <div className="mt-4 h-48 animate-pulse rounded-lg bg-slate-100" />
      ) : !data || data.total_reports === 0 ? (
        <div className="mt-4 rounded-lg border border-dashed border-slate-200 bg-slate-50 p-6 text-center text-xs text-slate-500">
          {t('overview.llmUsageEmpty')}
        </div>
      ) : (
        <div className="mt-4 space-y-4">
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
            <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
              <span className="block text-[11px] text-slate-500">{t('overview.totalTokens')}</span>
              <strong className="mt-0.5 block text-base font-bold text-slate-900 tabular-nums">
                {formatNumber(data.total_tokens, locale)}
              </strong>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
              <span className="block text-[11px] text-slate-500">{t('overview.promptTokens')}</span>
              <strong className="mt-0.5 block text-base font-bold text-slate-700 tabular-nums">
                {formatNumber(data.total_prompt_tokens, locale)}
              </strong>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
              <span className="block text-[11px] text-slate-500">
                {t('overview.completionTokens')}
              </span>
              <strong className="mt-0.5 block text-base font-bold text-slate-700 tabular-nums">
                {formatNumber(data.total_completion_tokens, locale)}
              </strong>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2">
              <span className="block text-[11px] text-slate-500">{t('overview.imagesAnalyzed')}</span>
              <strong className="mt-0.5 block text-base font-bold text-[#FF2442] tabular-nums">
                {formatNumber(data.total_images_sent, locale)}
              </strong>
            </div>
          </div>

          {data.daily.length > 0 && (
            <div className="h-48 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data.daily} margin={{ top: 6, right: 8, left: 0, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#64748B' }} />
                  <YAxis tick={{ fontSize: 11, fill: '#64748B' }} />
                  <Tooltip />
                  <Bar
                    dataKey="prompt_tokens"
                    stackId="tokens"
                    name={t('overview.promptTokens')}
                    fill="#0F172A"
                    radius={[0, 0, 0, 0]}
                  />
                  <Bar
                    dataKey="completion_tokens"
                    stackId="tokens"
                    name={t('overview.completionTokens')}
                    fill="#FF2442"
                    radius={[4, 4, 0, 0]}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          {data.by_model.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-600">
              <span className="font-semibold text-slate-700">{t('overview.byModelLabel')}:</span>
              {data.by_model.map((m) => (
                <span
                  key={m.model}
                  className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 tabular-nums"
                >
                  {m.model} · {m.reports} 份 · {formatNumber(m.total_tokens, locale)} tok
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
