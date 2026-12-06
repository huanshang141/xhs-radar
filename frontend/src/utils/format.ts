import type { AppLocale } from '../types/api'

export function formatNumber(
  value: number | null | undefined,
  locale: AppLocale = 'zh-CN',
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '0'
  return new Intl.NumberFormat(locale).format(value)
}

export function formatCompactNumber(
  value: number | null | undefined,
  locale: AppLocale = 'zh-CN',
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '0'
  if (locale === 'zh-CN' && value >= 10000) {
    return `${(value / 10000).toFixed(1)}w`
  }
  if (locale !== 'zh-CN' && value >= 10000) {
    return `${(value / 1000).toFixed(1)}k`
  }
  return new Intl.NumberFormat(locale).format(value)
}

export function formatHeat(
  value: number | null | undefined,
  locale: AppLocale = 'zh-CN',
): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '0.0'
  return value.toLocaleString(locale, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  })
}

export function formatDateTime(
  value: string | null | undefined,
  locale: AppLocale = 'zh-CN',
): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

export function formatFullDateTime(
  value: string | null | undefined,
  locale: AppLocale = 'zh-CN',
): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return new Intl.DateTimeFormat(locale, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(date)
}

export function formatRelativeTime(
  value: string | null | undefined,
  locale: AppLocale = 'zh-CN',
): string {
  if (!value) return locale === 'zh-CN' ? '从未' : 'Never'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const diffSec = Math.round((date.getTime() - Date.now()) / 1000)
  const absSec = Math.abs(diffSec)
  const rtf = new Intl.RelativeTimeFormat(locale === 'zh-CN' ? 'zh-CN' : 'en', { numeric: 'auto' })
  if (absSec < 60) return rtf.format(diffSec, 'second')
  const diffMin = Math.round(diffSec / 60)
  if (Math.abs(diffMin) < 60) return rtf.format(diffMin, 'minute')
  const diffHour = Math.round(diffMin / 60)
  if (Math.abs(diffHour) < 24) return rtf.format(diffHour, 'hour')
  const diffDay = Math.round(diffHour / 24)
  return rtf.format(diffDay, 'day')
}

export function safeExternalUrl(url: string | null | undefined): string | null {
  if (!url) return null
  const trimmed = url.trim()
  if (!trimmed) return null
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:') {
      return parsed.toString()
    }
    return null
  } catch {
    return null
  }
}
