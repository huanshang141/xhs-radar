import { useCallback, useEffect, useState } from 'react'
import { ExternalLink, Flame, RefreshCw, TrendingUp } from 'lucide-react'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api, getErrorMessage } from '../api/client'
import { EmptyState } from '../components/EmptyState'
import { KpiCard } from '../components/KpiCard'
import { NoteDetailDrawer } from '../components/NoteDetailDrawer'
import { Select } from '../components/Select'
import { useI18n } from '../i18n/I18nContext'
import type { NoteOut, TopicOut, TrendsResponse } from '../types/api'
import { formatHeat, formatNumber, safeExternalUrl } from '../utils/format'

export function TrendsPage() {
  const { locale, t } = useI18n()
  const [topics, setTopics] = useState<TopicOut[]>([])
  const [topicId, setTopicId] = useState<string>('')
  const [days, setDays] = useState<number>(14)
  const [bucket, setBucket] = useState<'day' | 'hour'>('day')
  const [kwMetric, setKwMetric] = useState<'dual' | 'heat' | 'count'>('dual')

  const [data, setData] = useState<TrendsResponse | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [selectedNote, setSelectedNote] = useState<NoteOut | null>(null)

  useEffect(() => {
    api
      .listTopics()
      .then(setTopics)
      .catch(() => {})
  }, [])

  const loadTrends = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.getTrends({
        topic_id: topicId || undefined,
        days,
        bucket,
      })
      setData(res)
    } catch (err) {
      setError(getErrorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [topicId, days, bucket])

  useEffect(() => {
    void loadTrends()
  }, [loadTrends])

  return (
    <div className="space-y-6">
      {/* Header & Controls */}
      <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">{t('trends.title')}</h1>
          <p className="mt-1 text-sm text-slate-500">{t('trends.subtitle')}</p>
        </div>

        <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center sm:gap-2.5">
          <Select
            ariaLabel={t('trends.selectTopic')}
            value={topicId}
            onChange={setTopicId}
            size="sm"
            className="w-full sm:w-auto sm:min-w-[140px]"
            options={[
              { value: '', label: t('trends.allTopics') },
              ...topics.map((tp) => ({ value: String(tp.id), label: tp.name })),
            ]}
          />

          <Select
            ariaLabel={t('trends.selectRange')}
            value={String(days)}
            onChange={(val) => setDays(Number(val))}
            size="sm"
            className="w-full sm:w-auto sm:min-w-[120px]"
            options={[
              { value: '7', label: t('trends.last7') },
              { value: '14', label: t('trends.last14') },
              { value: '30', label: t('trends.last30') },
            ]}
          />

          <div className="grid w-full grid-cols-2 rounded-lg border border-slate-300 bg-white p-0.5 sm:inline-flex sm:w-auto">
            {(['day', 'hour'] as const).map((b) => (
              <button
                key={b}
                type="button"
                data-bucket={b}
                onClick={() => setBucket(b)}
                className={`rounded-md px-3 py-1.5 text-center text-xs font-semibold transition ${
                  bucket === b ? 'bg-[#0F172A] text-white' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {b === 'day' ? t('trends.bucketDay') : t('trends.bucketHour')}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={() => void loadTrends()}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 sm:w-auto"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            {t('common.refresh')}
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {t('trends.loadError')}: {error}
        </div>
      )}

      {/* Summary KPIs */}
      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        <KpiCard
          label={t('trends.kpiNotes')}
          value={formatNumber(data?.summary_metrics.total_notes ?? 0, locale)}
          icon={TrendingUp}
          accent="indigo"
        />
        <KpiCard
          label={t('trends.kpiAvgHeat')}
          value={formatHeat(data?.summary_metrics.avg_heat_score ?? 0, locale)}
          icon={Flame}
          accent="coral"
        />
        <KpiCard
          label={t('trends.kpiTopHeat')}
          value={formatHeat(data?.summary_metrics.top_heat_score ?? 0, locale)}
          icon={Flame}
          accent="amber"
        />
        <KpiCard
          label={t('trends.kpiAvgDelta')}
          value={`${(data?.summary_metrics.avg_heat_delta ?? 0) >= 0 ? '+' : ''}${formatHeat(
            data?.summary_metrics.avg_heat_delta ?? 0,
            locale,
          )}`}
          icon={TrendingUp}
          accent="emerald"
        />
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-12">
        {/* Time-series Heat Chart */}
        <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5 xl:col-span-7">
          <h2 className="text-sm font-semibold text-slate-900">{t('trends.velocityTitle')}</h2>
          <p className="text-xs text-slate-500">
            {bucket === 'day' ? t('trends.velocityDescDay') : t('trends.velocityDescHour')}
          </p>

          {data && data.series.length > 0 ? (
            <div className="mt-4 h-60 w-full sm:h-72">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={data.series} margin={{ top: 10, right: 16, left: -10, bottom: 0 }}>
                  <defs>
                    <linearGradient id="coralHeat" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#FF2442" stopOpacity={0.22} />
                      <stop offset="95%" stopColor="#FF2442" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="bucket" minTickGap={20} tick={{ fontSize: 11, fill: '#64748B' }} />
                  <YAxis tick={{ fontSize: 11, fill: '#64748B' }} />
                  <Tooltip
                    contentStyle={{
                      borderRadius: '0.75rem',
                      borderColor: '#E2E8F0',
                      fontSize: '12px',
                    }}
                  />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  <Area
                    type="monotone"
                    dataKey="max_heat_score"
                    name={t('trends.maxHeat')}
                    stroke="#FF2442"
                    fill="url(#coralHeat)"
                    strokeWidth={2}
                  />
                  <Area
                    type="monotone"
                    dataKey="avg_heat_score"
                    name={t('trends.avgHeat')}
                    stroke="#0F172A"
                    fill="transparent"
                    strokeWidth={2}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="mt-6">
              <EmptyState
                icon={TrendingUp}
                title={t('trends.noSeries')}
                description={t('trends.noSeriesDesc')}
              />
            </div>
          )}
        </section>

        {/* Keyword Breakdown */}
        <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5 xl:col-span-5">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold text-slate-900">{t('trends.keywordTitle')}</h2>
              <p className="text-xs text-slate-500">{t('trends.keywordDesc')}</p>
            </div>
            <div className="inline-flex rounded-lg border border-slate-200/80 bg-slate-100/80 p-0.5">
              {(
                [
                  ['dual', t('trends.kwModeDual')],
                  ['heat', t('trends.kwModeHeat')],
                  ['count', t('trends.kwModeCount')],
                ] as const
              ).map(([mKey, mLabel]) => (
                <button
                  key={mKey}
                  type="button"
                  onClick={() => setKwMetric(mKey)}
                  className={`rounded-md px-2.5 py-1.5 text-[11px] font-semibold transition sm:px-2 sm:py-1 ${
                    kwMetric === mKey
                      ? 'bg-white text-[#0F172A] shadow-sm'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {mLabel}
                </button>
              ))}
            </div>
          </div>

          {data && data.keyword_breakdown.length > 0 ? (
            <div className="mt-4 h-60 w-full sm:h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={data.keyword_breakdown}
                  barGap={6}
                  maxBarSize={36}
                  margin={{ top: 10, right: kwMetric === 'heat' ? 12 : 4, left: kwMetric === 'count' ? 4 : -6, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" vertical={false} />
                  <XAxis
                    dataKey="keyword"
                    interval={0}
                    tickFormatter={(val: string) => (val.length > 6 ? `${val.slice(0, 6)}…` : val)}
                    tick={{ fontSize: 11, fill: '#64748B' }}
                  />
                  {(kwMetric === 'dual' || kwMetric === 'heat') && (
                    <YAxis
                      yAxisId="heat"
                      orientation="left"
                      tick={{ fontSize: 11, fill: '#BE123C' }}
                      axisLine={{ stroke: '#FECDD3' }}
                      tickLine={false}
                      width={46}
                    />
                  )}
                  {(kwMetric === 'dual' || kwMetric === 'count') && (
                    <YAxis
                      yAxisId="count"
                      orientation={kwMetric === 'count' ? 'left' : 'right'}
                      allowDecimals={false}
                      tick={{ fontSize: 11, fill: '#4F46E5' }}
                      axisLine={{ stroke: '#C7D2FE' }}
                      tickLine={false}
                      width={36}
                    />
                  )}
                  <Tooltip
                    contentStyle={{
                      borderRadius: '0.75rem',
                      borderColor: '#E2E8F0',
                      fontSize: '12px',
                    }}
                    formatter={(val: number, name: string) => [
                      name === t('trends.noteCount')
                        ? `${val}`
                        : formatHeat(Number(val)),
                      name,
                    ]}
                  />
                  <Legend wrapperStyle={{ fontSize: '12px' }} />
                  {(kwMetric === 'dual' || kwMetric === 'heat') && (
                    <Bar
                      yAxisId="heat"
                      dataKey="avg_heat_score"
                      name={t('trends.avgHeat')}
                      fill="#FF2442"
                      radius={[6, 6, 0, 0]}
                    />
                  )}
                  {kwMetric === 'heat' && (
                    <Bar
                      yAxisId="heat"
                      dataKey="max_heat_score"
                      name={t('trends.maxHeat')}
                      fill="#FDA4AF"
                      radius={[6, 6, 0, 0]}
                    />
                  )}
                  {(kwMetric === 'dual' || kwMetric === 'count') && (
                    <Bar
                      yAxisId="count"
                      dataKey="note_count"
                      name={t('trends.noteCount')}
                      fill="#6366F1"
                      radius={[6, 6, 0, 0]}
                    />
                  )}
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="mt-6">
              <EmptyState
                icon={Flame}
                title={t('trends.noKeywords')}
                description={t('trends.noKeywordsDesc')}
              />
            </div>
          )}
        </section>
      </div>

      {/* Rising Notes Leaderboard */}
      <section className="rounded-xl border border-[#E2E8F0] bg-white shadow-sm">
        <div className="border-b border-slate-100 px-5 py-4">
          <h2 className="text-sm font-semibold text-slate-900">{t('trends.risingTitle')}</h2>
          <p className="text-xs text-slate-500">{t('trends.risingDesc')}</p>
        </div>

        {data && data.rising_notes.length > 0 ? (
          <div className="divide-y divide-slate-100">
            {data.rising_notes.map((note, idx) => (
              <div
                key={note.id}
                className="flex flex-col gap-2.5 px-4 py-3.5 hover:bg-slate-50/70 sm:flex-row sm:items-center sm:justify-between sm:gap-3 sm:px-5"
              >
                <div className="flex min-w-0 flex-1 items-start gap-3">
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-100 text-xs font-bold text-slate-700 tabular-nums">
                    {idx + 1}
                  </span>
                  <div className="min-w-0 flex-1">
                    <button
                      type="button"
                      onClick={() => setSelectedNote(note)}
                      className="block w-full line-clamp-2 text-left text-sm font-semibold text-slate-900 hover:text-[#FF2442] sm:truncate"
                    >
                      {note.title || note.platform_note_id}
                    </button>
                    <p className="mt-0.5 truncate text-xs text-slate-500">
                      {note.matched_keywords.map((k) => `#${k}`).join(' · ')}
                    </p>
                  </div>
                </div>

                <div className="flex shrink-0 items-center justify-between gap-3 pl-10 sm:justify-end sm:pl-0">
                  <div className="flex items-center gap-2.5">
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-xs font-semibold tabular-nums ${
                        note.heat_delta >= 0
                          ? 'bg-emerald-50 text-emerald-700'
                          : 'bg-rose-50 text-rose-700'
                      }`}
                    >
                      {note.heat_delta >= 0 ? '+' : ''}
                      {formatHeat(note.heat_delta, locale)} {t('trends.deltaUnit')}
                    </span>
                    <span className="text-sm font-bold text-slate-900 tabular-nums">
                      {formatHeat(note.latest_heat_score, locale)}
                    </span>
                  </div>
                  {safeExternalUrl(note.note_url) && (
                    <a
                      href={safeExternalUrl(note.note_url)!}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="-m-1 p-1.5 text-slate-400 hover:text-[#FF2442]"
                      aria-label={t('notes.openOriginal')}
                    >
                      <ExternalLink className="h-4 w-4" />
                    </a>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="p-6">
            <EmptyState
              icon={Flame}
              title={t('trends.noRising')}
              description={t('trends.noRisingDesc')}
            />
          </div>
        )}
      </section>

      <NoteDetailDrawer
        noteId={selectedNote?.id ?? null}
        initialNote={selectedNote}
        onClose={() => setSelectedNote(null)}
      />
    </div>
  )
}
