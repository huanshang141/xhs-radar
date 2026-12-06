import { useI18n } from '../i18n/I18nContext'
import type { TranslationKey } from '../i18n/zh-CN'

interface StatusBadgeProps {
  status: string | boolean | null | undefined
  label?: string
  size?: 'sm' | 'md'
}

const STATUS_MAP: Record<string, { bg: string; text: string; dot?: string; labelKey?: TranslationKey }> = {
  valid: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', dot: 'bg-emerald-500', labelKey: 'badge.valid' },
  ok: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', dot: 'bg-emerald-500', labelKey: 'badge.ok' },
  success: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', dot: 'bg-emerald-500', labelKey: 'badge.success' },
  dispatched: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', dot: 'bg-emerald-500', labelKey: 'badge.dispatched' },
  active: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', dot: 'bg-emerald-500', labelKey: 'badge.active' },
  enabled: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', dot: 'bg-emerald-500', labelKey: 'badge.enabled' },
  positive: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', labelKey: 'badge.positive' },
  reported: { bg: 'bg-emerald-50 border-emerald-200', text: 'text-emerald-700', labelKey: 'badge.reported' },

  partial: { bg: 'bg-amber-50 border-amber-200', text: 'text-amber-700', dot: 'bg-amber-500', labelKey: 'badge.partial' },
  partial_failed: { bg: 'bg-amber-50 border-amber-200', text: 'text-amber-700', dot: 'bg-amber-500', labelKey: 'badge.partial_failed' },
  rate_limited: { bg: 'bg-amber-50 border-amber-200', text: 'text-amber-700', dot: 'bg-amber-500', labelKey: 'badge.rate_limited' },
  pending: { bg: 'bg-amber-50 border-amber-200', text: 'text-amber-700', dot: 'bg-amber-500', labelKey: 'badge.pending' },
  unverified: { bg: 'bg-slate-100 border-slate-200', text: 'text-slate-700', dot: 'bg-slate-400', labelKey: 'badge.unverified' },
  neutral: { bg: 'bg-slate-100 border-slate-200', text: 'text-slate-700', labelKey: 'badge.neutral' },
  mixed: { bg: 'bg-amber-50 border-amber-200', text: 'text-amber-700', labelKey: 'badge.mixed' },
  running: { bg: 'bg-sky-50 border-sky-200', text: 'text-sky-700', dot: 'bg-sky-500', labelKey: 'badge.running' },

  expired: { bg: 'bg-rose-50 border-rose-200', text: 'text-rose-700', dot: 'bg-rose-500', labelKey: 'badge.expired' },
  failed: { bg: 'bg-rose-50 border-rose-200', text: 'text-rose-700', dot: 'bg-rose-500', labelKey: 'badge.failed' },
  error: { bg: 'bg-rose-50 border-rose-200', text: 'text-rose-700', dot: 'bg-rose-500', labelKey: 'badge.error' },
  negative: { bg: 'bg-rose-50 border-rose-200', text: 'text-rose-700', labelKey: 'badge.negative' },

  live_api: { bg: 'bg-[#FFF1F2] border-[#FECDD3]', text: 'text-[#BE123C]', labelKey: 'badge.live_api' },
  fixture: { bg: 'bg-indigo-50 border-indigo-200', text: 'text-indigo-700', labelKey: 'badge.fixture' },
  rss_stub: { bg: 'bg-violet-50 border-violet-200', text: 'text-violet-700', labelKey: 'badge.rss_stub' },

  disabled: { bg: 'bg-slate-100 border-slate-200', text: 'text-slate-500', dot: 'bg-slate-400', labelKey: 'badge.disabled' },
  unreported: { bg: 'bg-slate-100 border-slate-200', text: 'text-slate-600', labelKey: 'badge.unreported' },
}

export function StatusBadge({ status, label, size = 'sm' }: StatusBadgeProps) {
  const { t } = useI18n()
  const key =
    typeof status === 'boolean'
      ? status
        ? 'enabled'
        : 'disabled'
      : String(status ?? 'unknown').toLowerCase()

  const style = STATUS_MAP[key] ?? {
    bg: 'bg-slate-100 border-slate-200',
    text: 'text-slate-700',
  }

  const display = label ?? (style.labelKey ? t(style.labelKey) : String(status ?? t('common.unknown')))
  const padding = size === 'sm' ? 'px-2 py-0.5 text-xs' : 'px-2.5 py-1 text-xs'

  return (
    <span
      className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border font-medium ${padding} ${style.bg} ${style.text}`}
    >
      {style.dot && <span className={`h-1.5 w-1.5 rounded-full ${style.dot}`} />}
      {display}
    </span>
  )
}
