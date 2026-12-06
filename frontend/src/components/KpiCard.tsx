import type { LucideIcon } from 'lucide-react'

interface KpiCardProps {
  label: string
  value: string | number
  icon: LucideIcon
  hint?: string
  accent?: 'coral' | 'emerald' | 'amber' | 'indigo' | 'slate'
  className?: string
}

const ACCENT_CLASSES: Record<NonNullable<KpiCardProps['accent']>, string> = {
  coral: 'bg-[#FFF1F2] text-[#FF2442] border-[#FFE4E6]',
  emerald: 'bg-emerald-50 text-emerald-600 border-emerald-100',
  amber: 'bg-amber-50 text-amber-600 border-amber-100',
  indigo: 'bg-indigo-50 text-indigo-600 border-indigo-100',
  slate: 'bg-slate-100 text-slate-700 border-slate-200',
}

export function KpiCard({ label, value, icon: Icon, hint, accent = 'slate', className = '' }: KpiCardProps) {
  return (
    <div className={`rounded-xl border border-[#E2E8F0] bg-white p-3.5 shadow-sm transition-shadow hover:shadow sm:p-5 ${className}`}>
      <div className="flex items-start justify-between gap-2.5 sm:gap-3">
        <div className="min-w-0">
          <p className="text-xs font-medium uppercase tracking-wider text-slate-500">{label}</p>
          <p className="mt-1.5 truncate text-xl font-bold tracking-tight text-[#0F172A] tabular-nums sm:mt-2 sm:text-2xl">
            {value}
          </p>
        </div>
        <div className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border sm:h-10 sm:w-10 ${ACCENT_CLASSES[accent]}`}>
          <Icon className="h-4 w-4 sm:h-5 sm:w-5" />
        </div>
      </div>
      {hint && <p className="mt-2 truncate text-xs text-slate-500 sm:mt-2.5">{hint}</p>}
    </div>
  )
}
