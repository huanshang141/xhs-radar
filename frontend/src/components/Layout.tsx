import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import {
  Activity,
  AlertTriangle,
  CalendarClock,
  FileBarChart2,
  Flame,
  Globe,
  LayoutDashboard,
  Menu,
  Radar,
  SearchCheck,
  Settings,
  Tags,
  X,
} from 'lucide-react'
import { api } from '../api/client'
import { useI18n } from '../i18n/I18nContext'
import type { TranslationKey } from '../i18n/zh-CN'
import type { HealthOut, SystemAlertOut } from '../types/api'

const NAV_ITEMS: Array<{
  to: string
  labelKey: TranslationKey
  icon: React.ComponentType<{ className?: string }>
  end?: boolean
}> = [
  { to: '/', labelKey: 'nav.overview', icon: LayoutDashboard, end: true },
  { to: '/topics', labelKey: 'nav.topics', icon: Tags },
  { to: '/schedules', labelKey: 'nav.schedules', icon: CalendarClock },
  { to: '/notes', labelKey: 'nav.notes', icon: SearchCheck },
  { to: '/trends', labelKey: 'nav.trends', icon: Flame },
  { to: '/reports', labelKey: 'nav.reports', icon: FileBarChart2 },
  { to: '/settings', labelKey: 'nav.settings', icon: Settings },
]

export function Layout() {
  const { locale, setLocale, t } = useI18n()
  const [mobileOpen, setMobileOpen] = useState(false)
  const [health, setHealth] = useState<HealthOut | null>(null)
  const [healthError, setHealthError] = useState(false)
  const [alerts, setAlerts] = useState<SystemAlertOut[]>([])
  const [dismissedAlertIds, setDismissedAlertIds] = useState<Record<string, boolean>>({})
  const location = useLocation()

  useEffect(() => {
    setMobileOpen(false)
  }, [location.pathname])

  useEffect(() => {
    if (!mobileOpen) return
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMobileOpen(false)
    }
    window.addEventListener('keydown', handleKey)
    return () => {
      document.body.style.overflow = prevOverflow
      window.removeEventListener('keydown', handleKey)
    }
  }, [mobileOpen])

  useEffect(() => {
    let active = true
    const fetchHealth = async () => {
      try {
        const res = await api.getHealth()
        if (active) {
          setHealth(res)
          setHealthError(false)
        }
      } catch {
        if (active) setHealthError(true)
      }
    }
    void fetchHealth()
    const timer = window.setInterval(fetchHealth, 30000)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [])

  useEffect(() => {
    let active = true
    const fetchAlerts = async () => {
      try {
        const res = await api.getSystemAlerts()
        if (active) setAlerts(res)
      } catch {
        // Ignore transient alert polling errors
      }
    }
    void fetchAlerts()
    const timer = window.setInterval(fetchAlerts, 60000)
    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [])

  const visibleAlerts = alerts.filter((a) => !dismissedAlertIds[a.id])

  const LanguageToggle = ({ compact = false }: { compact?: boolean }) => (
    <div
      className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-[11px] font-semibold"
      role="group"
      aria-label={t('lang.label')}
    >
      {!compact && <Globe className="mx-1.5 h-3 w-3 text-slate-400" />}
      <button
        type="button"
        onClick={() => void setLocale('zh-CN')}
        className={`rounded-md px-2.5 py-1 transition sm:px-2 sm:py-0.5 ${
          locale === 'zh-CN'
            ? 'bg-white text-[#FF2442] shadow-sm'
            : 'text-slate-500 hover:text-slate-900'
        }`}
      >
        {t('lang.zh')}
      </button>
      <button
        type="button"
        onClick={() => void setLocale('en-US')}
        className={`rounded-md px-2.5 py-1 transition sm:px-2 sm:py-0.5 ${
          locale === 'en-US'
            ? 'bg-white text-[#0F172A] shadow-sm'
            : 'text-slate-500 hover:text-slate-900'
        }`}
      >
        {t('lang.en')}
      </button>
    </div>
  )

  const schedulerLabel = health
    ? health.scheduler === 'running'
      ? t('status.schedulerRunning')
      : health.scheduler === 'disabled'
        ? t('status.schedulerDisabled')
        : health.scheduler
    : ''

  const SidebarContent = (
    <div className="flex h-full flex-col bg-white">
      <div className="flex h-16 items-center gap-3 border-b border-[#E2E8F0] px-5">
        <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#FF2442] text-white shadow-sm">
          <Radar className="h-5 w-5" />
        </div>
        <div className="min-w-0">
          <p className="truncate text-sm font-bold tracking-tight text-[#0F172A]">{t('app.brand')}</p>
          <p className="truncate text-[11px] text-slate-500">{t('app.subtitle')}</p>
        </div>
      </div>

      <nav className="flex-1 space-y-1 overflow-y-auto overscroll-contain px-3 py-4" aria-label={t('nav.ariaPrimary')}>
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon
          return (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
                  isActive
                    ? 'bg-[#FFF1F2] text-[#FF2442]'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span className="truncate">{t(item.labelKey)}</span>
            </NavLink>
          )
        })}
      </nav>

      <div className="space-y-3 border-t border-[#E2E8F0] p-4 pb-[max(1rem,env(safe-area-inset-bottom))]">
        <div className="flex items-center justify-between gap-2">
          <span className="text-[11px] font-medium text-slate-500">{t('lang.label')}</span>
          <LanguageToggle compact />
        </div>

        <div className="rounded-xl border border-slate-200 bg-[#F8FAFC] p-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
              <Activity className="h-3.5 w-3.5 text-slate-500" />
              {t('status.system')}
            </span>
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${
                healthError
                  ? 'bg-rose-50 text-rose-700'
                  : health?.status === 'ok'
                    ? 'bg-emerald-50 text-emerald-700'
                    : 'bg-slate-100 text-slate-600'
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  healthError
                    ? 'bg-rose-500'
                    : health?.status === 'ok'
                      ? 'bg-emerald-500'
                      : 'bg-slate-400'
                }`}
              />
              {healthError
                ? t('status.offline')
                : health
                  ? t('status.healthy')
                  : t('status.checking')}
            </span>
          </div>
          {health && (
            <div className="mt-2 flex items-center justify-between text-[11px] text-slate-500">
              <span>
                {t('status.scheduler')}: {schedulerLabel}
              </span>
              <span className="tabular-nums">v{health.version}</span>
            </div>
          )}
        </div>
      </div>
    </div>
  )

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#0F172A]">
      {/* Desktop Fixed Sidebar (>= 1024px) */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-[240px] border-r border-[#E2E8F0] bg-white lg:block">
        {SidebarContent}
      </aside>

      {/* Mobile Topbar (< 1024px) */}
      <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-2 border-b border-[#E2E8F0] bg-white/95 px-3.5 backdrop-blur sm:px-4 lg:hidden">
        <div className="flex min-w-0 items-center gap-2.5">
          <button
            type="button"
            onClick={() => setMobileOpen(true)}
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50"
            aria-label={t('nav.openMenu')}
            aria-expanded={mobileOpen}
          >
            <Menu className="h-5 w-5" />
          </button>
          <div className="flex min-w-0 items-center gap-2">
            <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[#FF2442] text-white">
              <Radar className="h-4 w-4" />
            </div>
            <span className="truncate text-sm font-bold tracking-tight text-[#0F172A]">{t('app.brand')}</span>
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <LanguageToggle compact />
          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
              healthError
                ? 'border-rose-200 bg-rose-50 text-rose-700'
                : 'border-emerald-200 bg-emerald-50 text-emerald-700'
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${healthError ? 'bg-rose-500' : 'bg-emerald-500'}`}
            />
            {healthError ? t('status.apiOffline') : t('status.live')}
          </span>
        </div>
      </header>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <div
            className="fixed inset-0 bg-slate-900/40"
            onClick={() => setMobileOpen(false)}
            aria-hidden="true"
          />
          <div className="relative z-10 flex h-full w-[260px] max-w-[85vw] flex-col border-r border-slate-200 bg-white shadow-xl">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="absolute right-3 top-4 rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              aria-label={t('nav.closeMenu')}
            >
              <X className="h-5 w-5" />
            </button>
            {SidebarContent}
          </div>
        </div>
      )}

      {/* Main Content */}
      <main className="min-w-0 lg:pl-[240px]">
        <div className="mx-auto max-w-7xl px-3.5 py-5 sm:px-6 sm:py-6 lg:px-8">
          {visibleAlerts.length > 0 && (
            <div className="mb-4 space-y-2">
              {visibleAlerts.map((alert) => {
                const isErr = alert.severity === 'error'
                return (
                  <div
                    key={alert.id}
                    className={`flex items-start justify-between gap-3 rounded-xl border px-4 py-3 text-xs shadow-sm ${
                      isErr
                        ? 'border-rose-200 bg-rose-50 text-rose-900'
                        : 'border-amber-200 bg-amber-50 text-amber-900'
                    }`}
                  >
                    <div className="flex min-w-0 items-start gap-2.5">
                      <AlertTriangle
                        className={`mt-0.5 h-4 w-4 shrink-0 ${
                          isErr ? 'text-rose-600' : 'text-amber-600'
                        }`}
                      />
                      <div className="min-w-0">
                        <p className="font-semibold">{alert.title}</p>
                        <p className="mt-0.5 break-words opacity-90">{alert.message}</p>
                      </div>
                    </div>
                    <div className="flex shrink-0 items-center gap-2">
                      <Link
                        to={alert.action_path}
                        className={`rounded-lg border px-2.5 py-1 font-semibold transition ${
                          isErr
                            ? 'border-rose-300 bg-white text-rose-700 hover:bg-rose-100'
                            : 'border-amber-300 bg-white text-amber-800 hover:bg-amber-100'
                        }`}
                      >
                        {t('alerts.inspect')}
                      </Link>
                      <button
                        type="button"
                        onClick={() =>
                          setDismissedAlertIds((prev) => ({ ...prev, [alert.id]: true }))
                        }
                        className="rounded p-1 opacity-60 hover:opacity-100"
                        aria-label={t('alerts.dismiss')}
                      >
                        <X className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                )
              })}
            </div>
          )}
          <Outlet />
        </div>
      </main>
    </div>
  )
}
