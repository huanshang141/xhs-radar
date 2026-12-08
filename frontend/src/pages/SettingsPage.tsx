import React, { Suspense, lazy, useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  ArrowLeftRight,
  Ban,
  Bell,
  BrainCircuit,
  Cpu,
  KeyRound,
  MessageSquareCode,
  ShieldCheck,
} from 'lucide-react'
import { useI18n } from '../i18n/I18nContext'
import type { TranslationKey } from '../i18n/zh-CN'

const CredentialsTab = lazy(() =>
  import('./settings/CredentialsTab').then((m) => ({ default: m.CredentialsTab })),
)
const LLMProvidersTab = lazy(() =>
  import('./settings/LLMProvidersTab').then((m) => ({ default: m.LLMProvidersTab })),
)
const PromptsTab = lazy(() =>
  import('./settings/PromptsTab').then((m) => ({ default: m.PromptsTab })),
)
const ChannelsTab = lazy(() =>
  import('./settings/ChannelsTab').then((m) => ({ default: m.ChannelsTab })),
)
const RiskControlTab = lazy(() =>
  import('./settings/RiskControlTab').then((m) => ({ default: m.RiskControlTab })),
)
const BlocklistTab = lazy(() =>
  import('./settings/BlocklistTab').then((m) => ({ default: m.BlocklistTab })),
)
const ConfigBackupTab = lazy(() =>
  import('./settings/ConfigBackupTab').then((m) => ({ default: m.ConfigBackupTab })),
)
const ExtensionsTab = lazy(() =>
  import('./settings/ExtensionsTab').then((m) => ({ default: m.ExtensionsTab })),
)

type TabId =
  | 'credentials'
  | 'llm'
  | 'prompts'
  | 'channels'
  | 'risk'
  | 'blocklist'
  | 'backup'
  | 'extensions'

const TABS: Array<{
  id: TabId
  labelKey: TranslationKey
  icon: React.ComponentType<{ className?: string }>
}> = [
  { id: 'credentials', labelKey: 'settings.tab.credentials', icon: KeyRound },
  { id: 'llm', labelKey: 'settings.tab.llm', icon: Cpu },
  { id: 'prompts', labelKey: 'settings.tab.prompts', icon: MessageSquareCode },
  { id: 'channels', labelKey: 'settings.tab.channels', icon: Bell },
  { id: 'risk', labelKey: 'settings.tab.risk', icon: ShieldCheck },
  { id: 'blocklist', labelKey: 'settings.tab.blocklist', icon: Ban },
  { id: 'backup', labelKey: 'settings.tab.backup', icon: ArrowLeftRight },
  { id: 'extensions', labelKey: 'settings.tab.extensions', icon: BrainCircuit },
]

export function SettingsPage() {
  const { t } = useI18n()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTab = (searchParams.get('tab') as TabId) || 'credentials'
  const [activeTab, setActiveTab] = useState<TabId>(
    TABS.some((tab) => tab.id === initialTab) ? initialTab : 'credentials',
  )

  useEffect(() => {
    const paramTab = searchParams.get('tab') as TabId | null
    if (paramTab && TABS.some((tab) => tab.id === paramTab)) {
      setActiveTab(paramTab)
    }
  }, [searchParams])

  const selectTab = (tab: TabId) => {
    setActiveTab(tab)
    setSearchParams({ tab })
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">
          {t('settings.title')}
        </h1>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-[#E2E8F0] pb-3">
        {TABS.map((tab) => {
          const Icon = tab.icon
          const isActive = activeTab === tab.id
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => selectTab(tab.id)}
              className={`inline-flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold transition sm:px-3.5 ${
                isActive
                  ? 'bg-[#0F172A] text-white shadow-sm'
                  : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900'
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {t(tab.labelKey)}
            </button>
          )
        })}
      </div>

      <Suspense
        fallback={
          <div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" />
        }
      >
        {activeTab === 'credentials' && <CredentialsTab />}
        {activeTab === 'llm' && <LLMProvidersTab />}
        {activeTab === 'prompts' && <PromptsTab />}
        {activeTab === 'channels' && <ChannelsTab />}
        {activeTab === 'risk' && <RiskControlTab />}
        {activeTab === 'blocklist' && <BlocklistTab />}
        {activeTab === 'backup' && <ConfigBackupTab />}
        {activeTab === 'extensions' && <ExtensionsTab />}
      </Suspense>
    </div>
  )
}
