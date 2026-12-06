import React, { useCallback, useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  Bell,
  Bot,
  BrainCircuit,
  Check,
  CheckCircle2,
  Cpu,
  Eye,
  History,
  KeyRound,
  MessageSquareCode,
  Pencil,
  Play,
  Plus,
  QrCode,
  RefreshCw,
  RotateCcw,
  Save,
  Send,
  ShieldCheck,
  Sparkles,
  Trash2,
} from 'lucide-react'
import { api, getErrorMessage } from '../api/client'
import { EmptyState } from '../components/EmptyState'
import { Modal } from '../components/Modal'
import { Select } from '../components/Select'
import { StatusBadge } from '../components/StatusBadge'
import { useToast } from '../components/ToastContext'
import { useI18n } from '../i18n/I18nContext'
import type { TranslationKey } from '../i18n/zh-CN'
import type {
  AssistantQueryResponse,
  ChannelOut,
  ChannelType,
  ChatMemoryLayer,
  ExtensionsStatusOut,
  LLMProviderOut,
  LLMProviderType,
  MemoryMode,
  MemoryRecordOut,
  MemoryScene,
  PlatformCredentialOut,
  PromptPresetOut,
  PromptPreviewResponse,
  PromptSettingsOut,
  PromptVersionOut,
  TopicOut,
  WebhookFormat,
  XhsQrSessionOut,
} from '../types/api'
import { formatDateTime } from '../utils/format'

type TabId = 'credentials' | 'llm' | 'prompts' | 'channels' | 'extensions'

const TABS: Array<{
  id: TabId
  labelKey: TranslationKey
  icon: React.ComponentType<{ className?: string }>
}> = [
  { id: 'credentials', labelKey: 'settings.tab.credentials', icon: KeyRound },
  { id: 'llm', labelKey: 'settings.tab.llm', icon: Cpu },
  { id: 'prompts', labelKey: 'settings.tab.prompts', icon: MessageSquareCode },
  { id: 'channels', labelKey: 'settings.tab.channels', icon: Bell },
  { id: 'extensions', labelKey: 'settings.tab.extensions', icon: BrainCircuit },
]

const MEMORY_LAYERS: ChatMemoryLayer[] = [
  'L0_BASIC_INFO',
  'L1_RAW',
  'L2_FACT',
  'L3_SUMMARY',
  'L4_IDENTITY',
  'L5_KNOWLEDGE',
  'L6_SCHEMA',
  'L7_INTENTION',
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
        <h1 className="text-xl font-bold tracking-tight text-[#0F172A] sm:text-2xl">{t('settings.title')}</h1>
        <p className="mt-1 text-sm text-slate-500">{t('settings.subtitle')}</p>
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

      {activeTab === 'credentials' && <CredentialsTab />}
      {activeTab === 'llm' && <LLMProvidersTab />}
      {activeTab === 'prompts' && <PromptsTab />}
      {activeTab === 'channels' && <ChannelsTab />}
      {activeTab === 'extensions' && <ExtensionsTab />}
    </div>
  )
}

/* ==================== TAB 1: CREDENTIALS ==================== */
function CredentialsTab() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [items, setItems] = useState<PlatformCredentialOut[]>([])
  const [loading, setLoading] = useState(true)
  const [verifyingId, setVerifyingId] = useState<number | null>(null)

  const [modalOpen, setModalOpen] = useState(false)
  const [name, setName] = useState(() => t('cred.defaultName'))
  const [authType, setAuthType] = useState<'curl' | 'cookie'>('curl')
  const [rawInput, setRawInput] = useState('')
  const [isActive, setIsActive] = useState(true)
  const [saving, setSaving] = useState(false)

  // QR Login Modal state
  const [qrModalOpen, setQrModalOpen] = useState(false)
  const [qrLabel, setQrLabel] = useState('')
  const [qrSession, setQrSession] = useState<XhsQrSessionOut | null>(null)
  const [qrLoading, setQrLoading] = useState(false)
  const [qrError, setQrError] = useState<string | null>(null)
  const [qrRemainingSec, setQrRemainingSec] = useState(0)
  const qrPollInFlightRef = useRef(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setItems(await api.listCredentials())
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [pushToast])

  useEffect(() => {
    void load()
  }, [load])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!rawInput.trim()) {
      pushToast({ title: t('cred.toastMissing'), message: t('cred.toastMissingMsg'), variant: 'error' })
      return
    }
    setSaving(true)
    try {
      await api.createCredential({
        name: name.trim() || t('cred.defaultName'),
        platform: 'xiaohongshu',
        auth_type: authType,
        raw_input: authType === 'curl' ? rawInput : undefined,
        cookie_str: authType === 'cookie' ? rawInput : undefined,
        is_active: isActive,
      })
      pushToast({ title: t('cred.toastSaved'), message: t('cred.toastSavedMsg'), variant: 'success' })
      setModalOpen(false)
      setRawInput('')
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleVerify = async (id: number) => {
    setVerifyingId(id)
    try {
      const res = await api.verifyCredential(id)
      pushToast({
        title: res.valid ? t('cred.toastVerified') : t('cred.toastVerifyState', { status: res.status }),
        message: res.message,
        variant: res.valid ? 'success' : 'error',
      })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setVerifyingId(null)
    }
  }

  const handleToggleActive = async (cred: PlatformCredentialOut) => {
    try {
      await api.updateCredential(cred.id, { is_active: !cred.is_active })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const handleDelete = async (cred: PlatformCredentialOut) => {
    try {
      await api.deleteCredential(cred.id)
      pushToast({ title: t('cred.toastDeleted'), message: cred.name, variant: 'info' })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const startQrSession = useCallback(
    async (customLabel?: string) => {
      setQrLoading(true)
      setQrError(null)
      try {
        const res = await api.startXhsQrLogin(customLabel?.trim() || undefined)
        setQrSession(res)
        setQrRemainingSec(res.expires_in_seconds)
      } catch (err) {
        setQrError(getErrorMessage(err))
      } finally {
        setQrLoading(false)
      }
    },
    [],
  )

  const openQrModal = () => {
    setQrModalOpen(true)
    setQrSession(null)
    setQrError(null)
    void startQrSession(qrLabel)
  }

  const closeQrModal = () => {
    const sid = qrSession?.session_id
    setQrModalOpen(false)
    setQrSession(null)
    setQrError(null)
    if (sid) {
      void api.cancelXhsQrLogin(sid).catch(() => {})
    }
  }

  // Poll QR status every 2 seconds while pending/scanned
  const qrSessionId = qrSession?.session_id
  const qrSessionStatus = qrSession?.status
  useEffect(() => {
    if (!qrModalOpen || !qrSessionId) return
    if (qrSessionStatus !== 'pending' && qrSessionStatus !== 'scanned') return

    let active = true
    const pollOnce = async () => {
      if (qrPollInFlightRef.current || !active) return
      qrPollInFlightRef.current = true
      try {
        const next = await api.pollXhsQrLogin(qrSessionId)
        if (!active) return
        setQrSession(next)
        setQrRemainingSec(next.expires_in_seconds)
        if (next.status === 'confirmed') {
          pushToast({
            title: t('cred.toastSaved'),
            message: next.message,
            variant: 'success',
          })
          void load()
        }
      } catch (err) {
        if (active) setQrError(getErrorMessage(err))
      } finally {
        qrPollInFlightRef.current = false
      }
    }

    const pollTimer = window.setInterval(() => {
      void pollOnce()
    }, 2000)

    return () => {
      active = false
      qrPollInFlightRef.current = false
      window.clearInterval(pollTimer)
    }
  }, [qrModalOpen, qrSessionId, qrSessionStatus, load, pushToast, t])

  // Auto-close QR modal shortly after login confirmation (separate effect so status change doesn't cancel timer)
  useEffect(() => {
    if (!qrModalOpen || qrSessionStatus !== 'confirmed') return
    const closeTimer = window.setTimeout(() => {
      setQrModalOpen(false)
      setQrSession(null)
    }, 900)
    return () => window.clearTimeout(closeTimer)
  }, [qrModalOpen, qrSessionStatus])

  // Local 1-second countdown timer for QR expiry
  useEffect(() => {
    if (!qrModalOpen || !qrSessionId) return
    if (qrSessionStatus !== 'pending' && qrSessionStatus !== 'scanned') return
    const tick = window.setInterval(() => {
      setQrRemainingSec((prev) => Math.max(prev - 1, 0))
    }, 1000)
    return () => window.clearInterval(tick)
  }, [qrModalOpen, qrSessionId, qrSessionStatus])

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">{t('cred.title')}</h2>
          <p className="text-xs text-slate-500">{t('cred.subtitle')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={openQrModal}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#E11D38]"
          >
            <QrCode className="h-4 w-4" />
            {t('cred.qrBtn')}
          </button>
          <button
            type="button"
            onClick={() => {
              setName(t('cred.defaultName'))
              setModalOpen(true)
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Plus className="h-4 w-4" />
            {t('cred.manualBtn')}
          </button>
        </div>
      </div>

      {loading && items.length === 0 ? (
        <div className="h-32 animate-pulse rounded-xl bg-white" />
      ) : items.length === 0 ? (
        <EmptyState
          icon={KeyRound}
          title={t('cred.emptyTitle')}
          description={t('cred.emptyDesc')}
          action={
            <button
              type="button"
              onClick={() => {
                setName(t('cred.defaultName'))
                setModalOpen(true)
              }}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white"
            >
              {t('cred.addBtn')}
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {items.map((cred) => (
            <div
              key={cred.id}
              className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">{cred.name}</h3>
                    <StatusBadge status={cred.status} />
                    {cred.is_active && <StatusBadge status="active" label={t('common.active')} />}
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {cred.platform} · {cred.auth_type} · {t('cred.verifiedAt')}{' '}
                    {formatDateTime(cred.last_verified_at, locale)}
                  </p>
                </div>
              </div>

              <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3 font-mono text-[11px] text-slate-600">
                <p className="truncate">Cookie: {cred.cookie_preview || '—'}</p>
                {cred.header_keys.length > 0 && (
                  <p className="mt-1 truncate text-slate-500">
                    Headers: {cred.header_keys.join(', ')}
                  </p>
                )}
              </div>

              {cred.last_error && (
                <p className="mt-2 rounded-md bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700">
                  {cred.last_error}
                </p>
              )}

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <button
                  type="button"
                  disabled={verifyingId === cred.id}
                  onClick={() => void handleVerify(cred.id)}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F172A] px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 sm:py-1.5"
                >
                  <ShieldCheck className="h-3.5 w-3.5" />
                  {verifyingId === cred.id ? t('cred.verifying') : t('cred.verifyBtn')}
                </button>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handleToggleActive(cred)}
                    className="rounded-lg border border-slate-200 px-2.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 sm:py-1.5"
                  >
                    {cred.is_active ? t('common.deactivate') : t('common.activate')}
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDelete(cred)}
                    className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 sm:p-1.5"
                    aria-label={`${t('common.delete')} ${cred.name}`}
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={t('cred.modalTitle')}
        subtitle={t('cred.modalSubtitle')}
        maxWidthClass="max-w-xl"
      >
        <form onSubmit={handleCreate} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('cred.fieldName')}</label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('cred.fieldFormat')}</label>
              <Select
                ariaLabel={t('cred.fieldFormat')}
                value={authType}
                onChange={(val) => setAuthType(val as 'curl' | 'cookie')}
                className="mt-1 w-full"
                options={[
                  { value: 'curl', label: t('cred.formatCurl') },
                  { value: 'cookie', label: t('cred.formatCookie') },
                ]}
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {authType === 'curl' ? t('cred.fieldInputCurl') : t('cred.fieldInputCookie')}
            </label>
            <textarea
              rows={6}
              required
              value={rawInput}
              onChange={(e) => setRawInput(e.target.value)}
              placeholder={
                authType === 'curl'
                  ? "curl 'https://edith.xiaohongshu.com/...' -H 'cookie: a1=...; web_session=...' ..."
                  : 'a1=...; web_session=...; webId=...'
              }
              className="mt-1 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs focus:border-[#FF2442] focus:outline-none"
            />
          </div>

          <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
            />
            {t('cred.setActive')}
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              {saving ? t('common.saving') : t('cred.saveBtn')}
            </button>
          </div>
        </form>
      </Modal>

      {/* QR Code Login Modal */}
      <Modal
        open={qrModalOpen}
        onClose={closeQrModal}
        title={t('cred.qrModalTitle')}
        subtitle={t('cred.qrModalSubtitle')}
        maxWidthClass="max-w-md"
      >
        <div className="space-y-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700">
              {t('cred.qrNameLabel')}
            </label>
            <input
              type="text"
              value={qrLabel}
              onChange={(e) => setQrLabel(e.target.value)}
              placeholder={t('cred.qrNamePlaceholder')}
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
            />
          </div>

          {qrError && (
            <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-700">
              {qrError}
            </div>
          )}

          <div className="flex flex-col items-center justify-center rounded-xl border border-slate-200 bg-[#F8FAFC] p-5">
            {qrLoading || !qrSession ? (
              <div className="flex h-52 w-52 flex-col items-center justify-center gap-2 text-xs text-slate-500">
                <RefreshCw className="h-6 w-6 animate-spin text-[#FF2442]" />
                <span>{t('cred.qrLoading')}</span>
              </div>
            ) : (
              <>
                <div className="relative overflow-hidden rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
                  <img
                    src={qrSession.qr_image_data_url}
                    alt="Xiaohongshu QR Login"
                    className={`h-44 w-44 max-w-full sm:h-48 sm:w-48 ${
                      qrSession.status !== 'confirmed' &&
                      (qrSession.status === 'expired' ||
                        qrSession.status === 'error' ||
                        qrRemainingSec === 0)
                        ? 'opacity-25 blur-[1px]'
                        : ''
                    }`}
                  />
                  {qrSession.status !== 'confirmed' &&
                    (qrSession.status === 'expired' ||
                      qrSession.status === 'error' ||
                      qrRemainingSec === 0) && (
                    <div className="absolute inset-0 flex flex-col items-center justify-center bg-white/75 p-3 text-center">
                      <button
                        type="button"
                        onClick={() => void startQrSession(qrLabel)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3.5 py-2 text-xs font-semibold text-white shadow hover:bg-[#E11D38]"
                      >
                        <RefreshCw className="h-3.5 w-3.5" />
                        {t('cred.qrExpiredBtn')}
                      </button>
                    </div>
                  )}
                  {qrSession.status === 'confirmed' && (
                    <div className="absolute inset-0 flex flex-col items-center justify-center bg-emerald-50/90 p-3 text-center text-emerald-700">
                      <CheckCircle2 className="h-10 w-10" />
                    </div>
                  )}
                </div>

                <p className="mt-3 text-center text-xs font-semibold text-slate-800">
                  {qrSession.message}
                </p>

                {(qrSession.status === 'pending' || qrSession.status === 'scanned') &&
                  qrRemainingSec > 0 && (
                    <p className="mt-1 text-[11px] text-slate-500 tabular-nums">
                      {t('cred.qrRemaining', { sec: qrRemainingSec })}
                    </p>
                  )}
              </>
            )}
          </div>

          <p className="text-[11px] text-slate-500">{t('cred.qrTip')}</p>
        </div>
      </Modal>
    </div>
  )
}

/* ==================== TAB 2: LLM PROVIDERS ==================== */
function LLMProvidersTab() {
  const { t } = useI18n()
  const { pushToast } = useToast()
  const [providers, setProviders] = useState<LLMProviderOut[]>([])
  const [loading, setLoading] = useState(true)
  const [testingId, setTestingId] = useState<number | null>(null)

  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<LLMProviderOut | null>(null)
  const [name, setName] = useState('')
  const [providerType, setProviderType] = useState<LLMProviderType>('openai_compat')
  const [baseUrl, setBaseUrl] = useState('https://api.deepseek.com')
  const [apiKey, setApiKey] = useState('')
  const [model, setModel] = useState('deepseek-chat')
  const [temperature, setTemperature] = useState(0.2)
  const [maxTokens, setMaxTokens] = useState(2048)
  const [isActive, setIsActive] = useState(true)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setProviders(await api.listProviders())
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [pushToast])

  useEffect(() => {
    void load()
  }, [load])

  const openCreate = () => {
    setEditing(null)
    setName('')
    setProviderType('openai_compat')
    setBaseUrl('https://api.deepseek.com')
    setApiKey('')
    setModel('deepseek-chat')
    setTemperature(0.2)
    setMaxTokens(2048)
    setIsActive(providers.length === 0)
    setModalOpen(true)
  }

  const openEdit = (p: LLMProviderOut) => {
    setEditing(p)
    setName(p.name)
    setProviderType((p.provider_type as LLMProviderType) || 'openai_compat')
    setBaseUrl(p.base_url)
    setApiKey('')
    setModel(p.model)
    setTemperature(p.temperature)
    setMaxTokens(p.max_tokens)
    setIsActive(p.is_active)
    setModalOpen(true)
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editing && !apiKey.trim()) {
      pushToast({ title: t('llm.toastKeyRequired'), variant: 'error' })
      return
    }
    setSaving(true)
    try {
      if (editing) {
        await api.updateProvider(editing.id, {
          name: name.trim(),
          provider_type: providerType,
          base_url: baseUrl.trim(),
          ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
          model: model.trim(),
          temperature: Number(temperature),
          max_tokens: Number(maxTokens),
          is_active: isActive,
        })
        pushToast({ title: t('llm.toastUpdated'), message: name, variant: 'success' })
      } else {
        await api.createProvider({
          name: name.trim(),
          provider_type: providerType,
          base_url: baseUrl.trim(),
          api_key: apiKey.trim(),
          model: model.trim(),
          temperature: Number(temperature),
          max_tokens: Number(maxTokens),
          is_active: isActive,
        })
        pushToast({ title: t('llm.toastAdded'), message: name, variant: 'success' })
      }
      setModalOpen(false)
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async (p: LLMProviderOut) => {
    setTestingId(p.id)
    try {
      const res = await api.testProvider(p.id)
      pushToast({
        title: res.ok
          ? t('llm.toastTestOk', { ms: Math.round(res.latency_ms) })
          : t('llm.toastTestFail'),
        message: res.ok ? res.reply_preview || res.model : res.error || t('common.unknown'),
        variant: res.ok ? 'success' : 'error',
      })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setTestingId(null)
    }
  }

  const handleActivate = async (p: LLMProviderOut) => {
    try {
      await api.activateProvider(p.id)
      pushToast({ title: t('llm.toastActivated'), message: `${p.name} (${p.model})`, variant: 'success' })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const handleDelete = async (p: LLMProviderOut) => {
    try {
      await api.deleteProvider(p.id)
      pushToast({ title: t('llm.toastDeleted'), message: p.name, variant: 'info' })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">{t('llm.title')}</h2>
          <p className="text-xs text-slate-500">{t('llm.subtitle')}</p>
        </div>
        <button
          type="button"
          onClick={openCreate}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#E11D38]"
        >
          <Plus className="h-4 w-4" />
          {t('llm.addBtn')}
        </button>
      </div>

      {loading && providers.length === 0 ? (
        <div className="h-32 animate-pulse rounded-xl bg-white" />
      ) : providers.length === 0 ? (
        <EmptyState
          icon={Cpu}
          title={t('llm.emptyTitle')}
          description={t('llm.emptyDesc')}
          action={
            <button
              type="button"
              onClick={openCreate}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white"
            >
              {t('llm.addBtn')}
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {providers.map((p) => (
            <div key={p.id} className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="truncate text-sm font-semibold text-slate-900">{p.name}</h3>
                    {p.is_active && <StatusBadge status="active" label={t('common.active')} />}
                    {p.last_test_status && (
                      <StatusBadge
                        status={p.last_test_status === 'ok' ? 'ok' : 'error'}
                        label={`${t('overview.testPrefix')}: ${p.last_test_status === 'ok' ? t('badge.ok') : t('badge.error')}`}
                      />
                    )}
                  </div>
                  <p className="mt-1 truncate text-xs text-slate-500">
                    {p.provider_type} · <strong>{p.model}</strong>
                  </p>
                </div>
              </div>

              <div className="mt-3 space-y-1 rounded-lg border border-slate-100 bg-slate-50 p-3 font-mono text-[11px] text-slate-600">
                <p className="truncate">Base URL: {p.base_url}</p>
                <p className="break-all">
                  API Key: {p.api_key_masked} · Temp: {p.temperature} · Max Tokens: {p.max_tokens}
                </p>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={testingId === p.id}
                    onClick={() => void handleTest(p)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:py-1.5"
                  >
                    <Play className="h-3.5 w-3.5" />
                    {testingId === p.id ? t('llm.testing') : t('llm.testBtn')}
                  </button>
                  {!p.is_active && (
                    <button
                      type="button"
                      onClick={() => void handleActivate(p)}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#0F172A] px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800 sm:py-1.5"
                    >
                      <Check className="h-3.5 w-3.5" />
                      {t('common.activate')}
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => openEdit(p)}
                    className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-slate-900 sm:p-1.5"
                    aria-label={`${t('common.edit')} ${p.name}`}
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDelete(p)}
                    className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 sm:p-1.5"
                    aria-label={`${t('common.delete')} ${p.name}`}
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? t('llm.modalEdit', { name: editing.name }) : t('llm.modalAdd')}
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('llm.fieldName')}</label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t('llm.fieldNamePlaceholder')}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('llm.fieldType')}</label>
              <select
                value={providerType}
                onChange={(e) => setProviderType(e.target.value as LLMProviderType)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="openai_compat">{t('llm.typeOpenai')}</option>
                <option value="anthropic_compat">{t('llm.typeAnthropic')}</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-semibold text-slate-700">{t('llm.fieldBaseUrl')}</label>
            <input
              type="url"
              required
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="https://api.deepseek.com"
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('llm.fieldModel')}</label>
              <input
                type="text"
                required
                value={model}
                onChange={(e) => setModel(e.target.value)}
                placeholder="deepseek-chat"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">
                {t('llm.fieldApiKey')} {editing && t('llm.fieldApiKeyKeep')}
              </label>
              <input
                type="password"
                required={!editing}
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                placeholder="sk-..."
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('llm.fieldTemp')}</label>
              <input
                type="number"
                step="0.1"
                min={0}
                max={2}
                value={temperature}
                onChange={(e) => setTemperature(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('llm.fieldMaxTokens')}</label>
              <input
                type="number"
                min={128}
                max={32768}
                value={maxTokens}
                onChange={(e) => setMaxTokens(Number(e.target.value))}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
              />
            </div>
          </div>

          <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => setIsActive(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
            />
            {t('llm.fieldActive')}
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              {saving ? t('common.saving') : t('llm.saveBtn')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}

/* ==================== TAB 3: PROMPT CONFIGURATION ==================== */
function PromptsTab() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [data, setData] = useState<PromptSettingsOut | null>(null)
  const [topics, setTopics] = useState<TopicOut[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState<string | null>(null)

  const [systemPrompt, setSystemPrompt] = useState('')
  const [userTemplate, setUserTemplate] = useState('')
  const [verName, setVerName] = useState('')
  const [verNote, setVerNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [switchingId, setSwitchingId] = useState<number | null>(null)

  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewTopicId, setPreviewTopicId] = useState<string>('')
  const [previewLoading, setPreviewLoading] = useState(false)
  const [previewResult, setPreviewResult] = useState<PromptPreviewResponse | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setLoadError(null)
    try {
      const [promptRes, topicsRes] = await Promise.all([
        api.getPromptSettings(),
        api.listTopics().catch(() => [] as TopicOut[]),
      ])
      setData(promptRes)
      setSystemPrompt(promptRes.system_prompt)
      setUserTemplate(promptRes.user_prompt_template)
      setTopics(topicsRes)
    } catch (err) {
      const msg = getErrorMessage(err)
      setLoadError(msg)
      pushToast({ title: t('prompts.loadError'), message: msg, variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [pushToast, t])

  useEffect(() => {
    void load()
  }, [load])

  const applyPreset = (preset: PromptPresetOut) => {
    setSystemPrompt(preset.system_prompt)
    setUserTemplate(preset.user_prompt_template)
    pushToast({
      title: t('prompts.toastPreset', {
        name: locale === 'zh-CN' ? preset.name_zh : preset.name_en,
      }),
      variant: 'info',
    })
  }

  const insertVariable = (varName: string) => {
    const token = `{{${varName}}}`
    setUserTemplate((prev) => (prev.endsWith('\n') || prev === '' ? `${prev}${token}` : `${prev} ${token}`))
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!systemPrompt.trim() || !userTemplate.trim()) {
      pushToast({ title: t('prompts.toastEmpty'), variant: 'error' })
      return
    }
    setSaving(true)
    try {
      const updated = await api.updatePromptSettings({
        system_prompt: systemPrompt.trim(),
        user_prompt_template: userTemplate.trim(),
        name: verName.trim() || null,
        change_note: verNote.trim() || null,
      })
      setData(updated)
      setSystemPrompt(updated.system_prompt)
      setUserTemplate(updated.user_prompt_template)
      setVerName('')
      setVerNote('')
      pushToast({ title: t('prompts.toastSaved'), message: t('prompts.toastSavedMsg'), variant: 'success' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleActivateVersion = async (v: PromptVersionOut) => {
    setSwitchingId(v.id)
    try {
      const updated = await api.activatePromptVersion(v.id)
      setData(updated)
      setSystemPrompt(updated.system_prompt)
      setUserTemplate(updated.user_prompt_template)
      pushToast({
        title: t('prompts.toastActivated'),
        message: `v${v.version} · ${v.name}`,
        variant: 'success',
      })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSwitchingId(null)
    }
  }

  const handleLoadVersionToEditor = (v: PromptVersionOut) => {
    setSystemPrompt(v.system_prompt)
    setUserTemplate(v.user_prompt_template)
    setVerName(`${v.name} (微调)`)
    pushToast({ title: t('prompts.loadToEditor'), message: `v${v.version} · ${v.name}`, variant: 'info' })
  }

  const handleDeleteVersion = async (v: PromptVersionOut) => {
    try {
      await api.deletePromptVersion(v.id)
      pushToast({ title: t('prompts.toastDeleted'), message: `v${v.version} · ${v.name}`, variant: 'info' })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const handleReset = async () => {
    setResetting(true)
    try {
      const resetRes = await api.resetPromptSettings()
      setData(resetRes)
      setSystemPrompt(resetRes.system_prompt)
      setUserTemplate(resetRes.user_prompt_template)
      pushToast({ title: t('prompts.toastReset'), variant: 'info' })
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setResetting(false)
    }
  }

  const runPreview = async (overrideTopicId?: string) => {
    const targetTid = overrideTopicId ?? previewTopicId
    setPreviewOpen(true)
    setPreviewLoading(true)
    try {
      const res = await api.previewPrompt({
        system_prompt: systemPrompt,
        user_prompt_template: userTemplate,
        topic_id: targetTid ? Number(targetTid) : null,
        days: 7,
      })
      setPreviewResult(res)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setPreviewLoading(false)
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-slate-900">{t('prompts.title')}</h2>
            {data && (
              <>
                <StatusBadge
                  status={data.is_custom ? 'active' : 'neutral'}
                  label={t('prompts.activeBadge', {
                    ver: data.active_version,
                    name: data.active_version_name,
                  })}
                />
                <span className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
                  {t('prompts.persistedBadge')}
                </span>
              </>
            )}
          </div>
          <p className="mt-1 text-xs text-slate-500">{t('prompts.subtitle')}</p>
        </div>
        {data?.updated_at && (
          <span className="text-xs text-slate-400 tabular-nums">
            {t('prompts.updatedAt')}: {formatDateTime(data.updated_at, locale)}
          </span>
        )}
      </div>

      {loadError && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-700">
          <span>
            {t('prompts.loadError')}: {loadError}
          </span>
          <button
            type="button"
            onClick={() => void load()}
            className="rounded-lg border border-rose-300 bg-white px-3 py-1.5 font-semibold text-rose-700 hover:bg-rose-100"
          >
            {t('prompts.retry')}
          </button>
        </div>
      )}

      {loading && !data ? (
        <div className="h-64 animate-pulse rounded-xl bg-white" />
      ) : (
        <form onSubmit={handleSave} className="space-y-5">
          {/* Quick Presets */}
          {data && data.presets.length > 0 && (
            <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm">
              <p className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
                <Sparkles className="h-3.5 w-3.5 text-[#FF2442]" />
                {t('prompts.presetsTitle')}
              </p>
              <div className="mt-3 grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
                {data.presets.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => applyPreset(preset)}
                    className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 text-left transition hover:border-[#FF2442] hover:bg-[#FFF1F2]/40"
                  >
                    <p className="text-xs font-semibold text-slate-900">
                      {locale === 'zh-CN' ? preset.name_zh : preset.name_en}
                    </p>
                    <p className="mt-1 line-clamp-2 text-[11px] text-slate-500">
                      {locale === 'zh-CN' ? preset.description_zh : preset.description_en}
                    </p>
                  </button>
                ))}
              </div>
            </div>
          )}

          {/* System Prompt */}
          <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
            <label htmlFor="system-prompt-editor" className="block text-sm font-semibold text-slate-900">
              {t('prompts.systemLabel')}
            </label>
            <p className="mt-0.5 text-xs text-slate-500">{t('prompts.systemHint')}</p>
            <textarea
              id="system-prompt-editor"
              rows={9}
              required
              value={systemPrompt}
              onChange={(e) => setSystemPrompt(e.target.value)}
              className="mt-3 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs leading-relaxed text-slate-800 focus:border-[#FF2442] focus:outline-none focus:ring-1 focus:ring-[#FF2442]"
            />
          </div>

          {/* User Prompt Template + Variable Chips */}
          <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
            <label htmlFor="user-prompt-editor" className="block text-sm font-semibold text-slate-900">
              {t('prompts.userLabel')}
            </label>
            <p className="mt-0.5 text-xs text-slate-500">{t('prompts.userHint')}</p>

            {data && (
              <div className="mt-2.5 flex flex-wrap gap-2">
                {data.variables.map((v) => (
                  <button
                    key={v.name}
                    type="button"
                    onClick={() => insertVariable(v.name)}
                    title={locale === 'zh-CN' ? v.description_zh : v.description_en}
                    className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 sm:py-1"
                  >
                    <span className="font-mono text-[11px]">{`{{${v.name}}}`}</span>
                    <span className="text-[11px] text-indigo-500">
                      {locale === 'zh-CN' ? v.label_zh : v.label_en}
                    </span>
                  </button>
                ))}
              </div>
            )}

            <textarea
              id="user-prompt-editor"
              rows={7}
              required
              value={userTemplate}
              onChange={(e) => setUserTemplate(e.target.value)}
              className="mt-3 w-full rounded-lg border border-slate-300 p-3 font-mono text-xs leading-relaxed text-slate-800 focus:border-[#FF2442] focus:outline-none focus:ring-1 focus:ring-[#FF2442]"
            />
          </div>

          {/* Version Metadata & Action Bar */}
          <div className="space-y-4 rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  {t('prompts.verNameLabel')}
                </label>
                <input
                  type="text"
                  value={verName}
                  onChange={(e) => setVerName(e.target.value)}
                  placeholder={t('prompts.verNamePlaceholder')}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700">
                  {t('prompts.verNoteLabel')}
                </label>
                <input
                  type="text"
                  value={verNote}
                  onChange={(e) => setVerNote(e.target.value)}
                  placeholder={t('prompts.verNotePlaceholder')}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4">
              <div className="flex flex-wrap items-center gap-2.5">
                <button
                  type="button"
                  onClick={() => void runPreview()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <Eye className="h-3.5 w-3.5" />
                  {t('prompts.previewBtn')}
                </button>
                <button
                  type="button"
                  disabled={resetting}
                  onClick={() => void handleReset()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-semibold text-slate-600 hover:bg-slate-50 disabled:opacity-50"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  {resetting ? t('prompts.resetting') : t('prompts.resetBtn')}
                </button>
              </div>
              <button
                type="submit"
                disabled={saving}
                className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
              >
                <Save className="h-3.5 w-3.5" />
                {saving ? t('common.saving') : t('prompts.saveNewVersion')}
              </button>
            </div>
          </div>
        </form>
      )}

      {/* Version History & Rollback */}
      {data && data.versions && data.versions.length > 0 && (
        <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
          <div className="flex items-center gap-2">
            <History className="h-4 w-4 text-[#FF2442]" />
            <h3 className="text-sm font-semibold text-slate-900">{t('prompts.historyTitle')}</h3>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">{t('prompts.historySubtitle')}</p>

          <div className="mt-4 divide-y divide-slate-100 rounded-xl border border-slate-200">
            {data.versions.map((ver) => (
              <div
                key={ver.id}
                className={`flex flex-col gap-3 px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between ${
                  ver.is_active ? 'bg-[#FFF1F2]/35' : 'bg-white'
                }`}
              >
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-white">
                      v{ver.version}
                    </span>
                    <span className="font-semibold text-slate-900">{ver.name}</span>
                    {ver.is_active && (
                      <StatusBadge status="active" label={t('prompts.currentActive')} />
                    )}
                    <span className="text-[11px] text-slate-400 tabular-nums">
                      {formatDateTime(ver.created_at, locale)}
                    </span>
                  </div>
                  {ver.change_note && (
                    <p className="mt-1 text-slate-600">{ver.change_note}</p>
                  )}
                </div>

                <div className="flex shrink-0 flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleLoadVersionToEditor(ver)}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 sm:py-1"
                  >
                    {t('prompts.loadToEditor')}
                  </button>
                  {!ver.is_active && (
                    <>
                      <button
                        type="button"
                        disabled={switchingId === ver.id}
                        onClick={() => void handleActivateVersion(ver)}
                        className="rounded-lg bg-[#0F172A] px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 sm:py-1"
                      >
                        {t('prompts.activateVersion')}
                      </button>
                      <button
                        type="button"
                        onClick={() => void handleDeleteVersion(ver)}
                        className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 sm:p-1.5"
                        aria-label={`${t('common.delete')} v${ver.version}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Preview Modal */}
      <Modal
        open={previewOpen}
        onClose={() => setPreviewOpen(false)}
        title={t('prompts.previewModalTitle')}
        subtitle={
          previewResult
            ? previewResult.used_real_notes
              ? t('prompts.previewModalReal', { count: previewResult.sample_note_count })
              : t('prompts.previewModalSample', { count: previewResult.sample_note_count })
            : undefined
        }
        maxWidthClass="max-w-3xl"
      >
        <div className="space-y-4">
          {topics.length > 0 && (
            <div className="flex flex-wrap items-center gap-3">
              <label className="text-xs font-semibold text-slate-700">
                {t('prompts.previewTopicLabel')}
              </label>
              <select
                value={previewTopicId}
                onChange={(e) => {
                  const val = e.target.value
                  setPreviewTopicId(val)
                  void runPreview(val)
                }}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs"
              >
                <option value="">{t('prompts.previewSampleOpt')}</option>
                {topics.map((tp) => (
                  <option key={tp.id} value={tp.id}>
                    {tp.name}
                  </option>
                ))}
              </select>
            </div>
          )}

          {previewLoading ? (
            <div className="h-48 animate-pulse rounded-xl bg-slate-100" />
          ) : previewResult ? (
            <div className="space-y-4">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  {t('prompts.previewSystemHeading')}
                </h3>
                <pre className="mt-1.5 max-h-56 overflow-auto whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-3.5 font-mono text-xs text-slate-800">
                  {previewResult.system_prompt}
                </pre>
              </div>
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                  {t('prompts.previewUserHeading')}
                </h3>
                <pre className="mt-1.5 max-h-72 overflow-auto whitespace-pre-wrap rounded-xl border border-slate-200 bg-slate-50 p-3.5 font-mono text-xs text-slate-800">
                  {previewResult.user_prompt}
                </pre>
              </div>
            </div>
          ) : null}
        </div>
      </Modal>
    </div>
  )
}

/* ==================== TAB 4: NOTIFICATION CHANNELS ==================== */
function ChannelsTab() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [channels, setChannels] = useState<ChannelOut[]>([])
  const [loading, setLoading] = useState(true)
  const [testingId, setTestingId] = useState<number | null>(null)

  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<ChannelOut | null>(null)
  const [name, setName] = useState('')
  const [channelType, setChannelType] = useState<ChannelType>('webhook')
  const [webhookFormat, setWebhookFormat] = useState<WebhookFormat>('generic')
  const [webhookUrl, setWebhookUrl] = useState('')
  const [webhookSecret, setWebhookSecret] = useState('')

  const [smtpHost, setSmtpHost] = useState('smtp.example.com')
  const [smtpPort, setSmtpPort] = useState(587)
  const [smtpUsername, setSmtpUsername] = useState('')
  const [smtpPassword, setSmtpPassword] = useState('')
  const [smtpFrom, setSmtpFrom] = useState('')
  const [smtpTo, setSmtpTo] = useState('')
  const [smtpTls, setSmtpTls] = useState(true)
  const [enabled, setEnabled] = useState(true)
  const [saving, setSaving] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setChannels(await api.listChannels())
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [pushToast])

  useEffect(() => {
    void load()
  }, [load])

  const openCreate = () => {
    setEditing(null)
    setName('')
    setChannelType('webhook')
    setWebhookFormat('generic')
    setWebhookUrl('')
    setWebhookSecret('')
    setSmtpHost('smtp.example.com')
    setSmtpPort(587)
    setSmtpUsername('')
    setSmtpPassword('')
    setSmtpFrom('')
    setSmtpTo('')
    setSmtpTls(true)
    setEnabled(true)
    setModalOpen(true)
  }

  const openEdit = (ch: ChannelOut) => {
    setEditing(ch)
    setName(ch.name)
    setChannelType((ch.channel_type as ChannelType) || 'webhook')
    setWebhookFormat((ch.webhook_format as WebhookFormat) || 'generic')
    const cfg = ch.config_masked || {}
    setWebhookUrl(String(cfg.url ?? ''))
    setWebhookSecret('')
    setSmtpHost(String(cfg.host ?? 'smtp.example.com'))
    setSmtpPort(Number(cfg.port ?? 587))
    setSmtpUsername(String(cfg.username ?? ''))
    setSmtpPassword('')
    setSmtpFrom(String(cfg.from_addr ?? ''))
    setSmtpTo(Array.isArray(cfg.to_addrs) ? cfg.to_addrs.join(', ') : String(cfg.to_addrs ?? ''))
    setSmtpTls(cfg.use_tls !== false)
    setEnabled(ch.enabled)
    setModalOpen(true)
  }

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault()

    setSaving(true)
    try {
      if (editing) {
        let config_json: Record<string, unknown> | undefined
        const prevCfg = editing.config_masked || {}

        if (channelType === 'webhook') {
          const prevUrl = String(prevCfg.url ?? '')
          const trimmedUrl = webhookUrl.trim()
          const urlUnchangedOrMasked = trimmedUrl === prevUrl || trimmedUrl.includes('****')
          const nextCfg: Record<string, unknown> = {}
          if (!urlUnchangedOrMasked && trimmedUrl) {
            nextCfg.url = trimmedUrl
          }
          if (webhookSecret.trim()) {
            nextCfg.secret = webhookSecret.trim()
          }
          if (Object.keys(nextCfg).length > 0) {
            config_json = nextCfg
          }
        } else {
          const prevTo = Array.isArray(prevCfg.to_addrs)
            ? prevCfg.to_addrs.join(', ')
            : String(prevCfg.to_addrs ?? '')
          const nextToList = smtpTo
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean)
          const smtpFieldsChanged =
            smtpHost.trim() !== String(prevCfg.host ?? '') ||
            Number(smtpPort) !== Number(prevCfg.port ?? 587) ||
            smtpUsername.trim() !== String(prevCfg.username ?? '') ||
            smtpFrom.trim() !== String(prevCfg.from_addr ?? '') ||
            nextToList.join(', ') !== prevTo ||
            smtpTls !== (prevCfg.use_tls !== false)

          if (smtpFieldsChanged || smtpPassword.trim()) {
            config_json = {
              host: smtpHost.trim(),
              port: Number(smtpPort),
              username: smtpUsername.trim(),
              ...(smtpPassword.trim() ? { password: smtpPassword.trim() } : {}),
              from_addr: smtpFrom.trim(),
              to_addrs: nextToList,
              use_tls: smtpTls,
            }
          }
        }

        await api.updateChannel(editing.id, {
          name: name.trim(),
          channel_type: channelType,
          webhook_format: channelType === 'webhook' ? webhookFormat : null,
          ...(config_json ? { config_json } : {}),
          enabled,
        })
        pushToast({ title: t('chan.toastUpdated'), message: name, variant: 'success' })
      } else {
        const config_json =
          channelType === 'webhook'
            ? {
                url: webhookUrl.trim(),
                ...(webhookSecret.trim() ? { secret: webhookSecret.trim() } : {}),
              }
            : {
                host: smtpHost.trim(),
                port: Number(smtpPort),
                username: smtpUsername.trim(),
                ...(smtpPassword.trim() ? { password: smtpPassword.trim() } : {}),
                from_addr: smtpFrom.trim(),
                to_addrs: smtpTo
                  .split(',')
                  .map((s) => s.trim())
                  .filter(Boolean),
                use_tls: smtpTls,
              }

        await api.createChannel({
          name: name.trim(),
          channel_type: channelType,
          webhook_format: channelType === 'webhook' ? webhookFormat : null,
          config_json,
          enabled,
        })
        pushToast({ title: t('chan.toastAdded'), message: name, variant: 'success' })
      }
      setModalOpen(false)
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async (ch: ChannelOut, dryRun: boolean) => {
    setTestingId(ch.id)
    try {
      const res = await api.testChannel(ch.id, dryRun)
      pushToast({
        title: res.ok
          ? dryRun
            ? t('chan.toastDryOk')
            : t('chan.toastLiveOk')
          : t('chan.toastTestFail'),
        message: res.ok ? res.channel_type : res.error || t('common.unknown'),
        variant: res.ok ? 'success' : 'error',
      })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setTestingId(null)
    }
  }

  const handleToggle = async (ch: ChannelOut) => {
    try {
      await api.updateChannel(ch.id, { enabled: !ch.enabled })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  const handleDelete = async (ch: ChannelOut) => {
    try {
      await api.deleteChannel(ch.id)
      pushToast({ title: t('chan.toastDeleted'), message: ch.name, variant: 'info' })
      await load()
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900">{t('chan.title')}</h2>
          <p className="text-xs text-slate-500">{t('chan.subtitle')}</p>
        </div>
        <button
          type="button"
          onClick={openCreate}
          className="inline-flex items-center gap-1.5 rounded-lg bg-[#FF2442] px-3.5 py-2 text-xs font-semibold text-white hover:bg-[#E11D38]"
        >
          <Plus className="h-4 w-4" />
          {t('chan.addBtn')}
        </button>
      </div>

      {loading && channels.length === 0 ? (
        <div className="h-32 animate-pulse rounded-xl bg-white" />
      ) : channels.length === 0 ? (
        <EmptyState
          icon={Bell}
          title={t('chan.emptyTitle')}
          description={t('chan.emptyDesc')}
          action={
            <button
              type="button"
              onClick={openCreate}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white"
            >
              {t('chan.addBtn')}
            </button>
          }
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {channels.map((ch) => (
            <div key={ch.id} className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
              <div className="flex items-start justify-between gap-2">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-sm font-semibold text-slate-900">{ch.name}</h3>
                    <StatusBadge status={ch.enabled} />
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs font-medium text-slate-700">
                      {ch.channel_type === 'webhook'
                        ? `webhook · ${ch.webhook_format || 'generic'}`
                        : 'email_smtp'}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-slate-500">
                    {t('chan.lastSent')}: {formatDateTime(ch.last_sent_at, locale)}
                  </p>
                </div>
              </div>

              <pre className="mt-3 overflow-x-auto rounded-lg border border-slate-100 bg-slate-50 p-3 font-mono text-[11px] text-slate-600">
                {JSON.stringify(ch.config_masked, null, 2)}
              </pre>

              {ch.last_error && (
                <p className="mt-2 rounded-md bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700">
                  {ch.last_error}
                </p>
              )}

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={testingId === ch.id}
                    onClick={() => void handleTest(ch, true)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 sm:py-1.5"
                  >
                    <Send className="h-3 w-3" />
                    {t('chan.testDry')}
                  </button>
                  <button
                    type="button"
                    disabled={testingId === ch.id}
                    onClick={() => void handleTest(ch, false)}
                    className="inline-flex items-center gap-1 rounded-lg bg-[#0F172A] px-2.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50 sm:py-1.5"
                  >
                    {t('chan.testLive')}
                  </button>
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void handleToggle(ch)}
                    className="rounded-lg border border-slate-200 px-2.5 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50 sm:py-1.5"
                  >
                    {ch.enabled ? t('common.disable') : t('common.enable')}
                  </button>
                  <button
                    type="button"
                    onClick={() => openEdit(ch)}
                    className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 sm:p-1.5"
                    aria-label={`${t('common.edit')} ${ch.name}`}
                  >
                    <Pencil className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleDelete(ch)}
                    className="rounded-lg p-2 text-slate-400 hover:bg-rose-50 hover:text-rose-600 sm:p-1.5"
                    aria-label={`${t('common.delete')} ${ch.name}`}
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <Modal
        open={modalOpen}
        onClose={() => setModalOpen(false)}
        title={editing ? t('chan.modalEdit', { name: editing.name }) : t('chan.modalAdd')}
        maxWidthClass="max-w-lg"
      >
        <form onSubmit={handleSave} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('chan.fieldName')}</label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t('chan.fieldNamePlaceholder')}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('chan.fieldType')}</label>
              <Select
                ariaLabel={t('chan.fieldType')}
                value={channelType}
                onChange={(val) => setChannelType(val as ChannelType)}
                className="mt-1 w-full"
                options={[
                  { value: 'webhook', label: t('chan.typeWebhook') },
                  { value: 'email_smtp', label: t('chan.typeEmail') },
                ]}
              />
            </div>
          </div>

          {channelType === 'webhook' ? (
            <>
              <div>
                <label className="block text-xs font-semibold text-slate-700">{t('chan.fieldFormat')}</label>
                <select
                  value={webhookFormat}
                  onChange={(e) => setWebhookFormat(e.target.value as WebhookFormat)}
                  className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  <option value="generic">{t('chan.formatGeneric')}</option>
                  <option value="feishu">{t('chan.formatFeishu')}</option>
                  <option value="dingtalk">{t('chan.formatDingtalk')}</option>
                  <option value="wecom">{t('chan.formatWecom')}</option>
                  <option value="slack">{t('chan.formatSlack')}</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700">{t('chan.fieldWebhookUrl')}</label>
                <input
                  type="url"
                  required={!editing}
                  value={webhookUrl}
                  onChange={(e) => setWebhookUrl(e.target.value)}
                  placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
                />
                {editing && (
                  <p className="mt-1 text-[11px] text-slate-500">{t('chan.fieldWebhookUrlHint')}</p>
                )}
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700">{t('chan.fieldSecret')}</label>
                <input
                  type="password"
                  value={webhookSecret}
                  onChange={(e) => setWebhookSecret(e.target.value)}
                  placeholder={editing ? t('chan.keepSecretPlaceholder') : t('chan.fieldSecretPlaceholder')}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 font-mono text-xs"
                />
              </div>
            </>
          ) : (
            <div className="space-y-3">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="sm:col-span-2">
                  <label className="block text-xs font-semibold text-slate-700">{t('chan.smtpHost')}</label>
                  <input
                    type="text"
                    required
                    value={smtpHost}
                    onChange={(e) => setSmtpHost(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">{t('chan.smtpPort')}</label>
                  <input
                    type="number"
                    required
                    value={smtpPort}
                    onChange={(e) => setSmtpPort(Number(e.target.value))}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm tabular-nums"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">{t('chan.smtpUser')}</label>
                  <input
                    type="text"
                    value={smtpUsername}
                    onChange={(e) => setSmtpUsername(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">{t('chan.smtpPass')}</label>
                  <input
                    type="password"
                    value={smtpPassword}
                    onChange={(e) => setSmtpPassword(e.target.value)}
                    placeholder={editing ? t('chan.keepSecretPlaceholder') : 'SMTP password'}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="block text-xs font-semibold text-slate-700">{t('chan.smtpFrom')}</label>
                  <input
                    type="email"
                    required
                    value={smtpFrom}
                    onChange={(e) => setSmtpFrom(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
                <div>
                  <label className="block text-xs font-semibold text-slate-700">{t('chan.smtpTo')}</label>
                  <input
                    type="text"
                    required
                    value={smtpTo}
                    onChange={(e) => setSmtpTo(e.target.value)}
                    placeholder="user@example.com"
                    className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  />
                </div>
              </div>
              <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
                <input
                  type="checkbox"
                  checked={smtpTls}
                  onChange={(e) => setSmtpTls(e.target.checked)}
                  className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
                />
                {t('chan.smtpTls')}
              </label>
            </div>
          )}

          <label className="flex items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-slate-300 text-[#FF2442]"
            />
            {t('chan.fieldEnabled')}
          </label>

          <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
            <button
              type="button"
              onClick={() => setModalOpen(false)}
              className="rounded-lg border border-slate-200 px-4 py-2 text-xs font-semibold text-slate-700"
            >
              {t('common.cancel')}
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              {saving ? t('common.saving') : t('chan.saveBtn')}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}

/* ==================== TAB 5: ASSISTANT & HY-MEMORY ==================== */
function ExtensionsTab() {
  const { locale, t } = useI18n()
  const { pushToast } = useToast()
  const [status, setStatus] = useState<ExtensionsStatusOut | null>(null)
  const [memories, setMemories] = useState<MemoryRecordOut[]>([])
  const [loading, setLoading] = useState(true)

  // Memory form
  const [userId, setUserId] = useState('default_user')
  const [loadedUserId, setLoadedUserId] = useState('default_user')
  const [scene, setScene] = useState<MemoryScene>('chat')
  const [layer, setLayer] = useState<ChatMemoryLayer>('L2_FACT')
  const [mode, setMode] = useState<MemoryMode>('pro')
  const [content, setContent] = useState('')
  const [savingMemory, setSavingMemory] = useState(false)

  // Assistant query
  const [query, setQuery] = useState('')
  const [querying, setQuerying] = useState(false)
  const [queryResult, setQueryResult] = useState<AssistantQueryResponse | null>(null)

  const loadAll = useCallback(
    async (overrideUserId?: string) => {
      const targetUser = (overrideUserId ?? loadedUserId).trim() || 'default_user'
      setLoading(true)
      try {
        const [statusRes, memRes] = await Promise.all([
          api.getExtensionsStatus(),
          api.listMemories({ user_id: targetUser, scene, limit: 30 }),
        ])
        setStatus(statusRes)
        setMemories(memRes.items)
      } catch (err) {
        pushToast({ title: getErrorMessage(err), variant: 'error' })
      } finally {
        setLoading(false)
      }
    },
    [loadedUserId, scene, pushToast],
  )

  useEffect(() => {
    void loadAll()
  }, [loadAll])

  const commitUserId = () => {
    const normalized = userId.trim() || 'default_user'
    if (normalized !== userId) setUserId(normalized)
    if (normalized !== loadedUserId) {
      setLoadedUserId(normalized)
    }
  }

  const handleRemember = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!content.trim()) return
    const activeUser = userId.trim() || 'default_user'
    setSavingMemory(true)
    try {
      await api.createMemory({
        user_id: activeUser,
        scene,
        layer,
        mode,
        content: content.trim(),
      })
      setContent('')
      setLoadedUserId(activeUser)
      pushToast({ title: t('ext.toastMemSaved'), message: `${scene} · ${layer}`, variant: 'success' })
      await loadAll(activeUser)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setSavingMemory(false)
    }
  }

  const handleAssistantQuery = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!query.trim()) return
    const activeUser = userId.trim() || 'default_user'
    setQuerying(true)
    try {
      const res = await api.queryAssistant({
        query: query.trim(),
        user_id: activeUser,
        scene,
      })
      setQueryResult(res)
      setLoadedUserId(activeUser)
      await loadAll(activeUser)
    } catch (err) {
      pushToast({ title: getErrorMessage(err), variant: 'error' })
    } finally {
      setQuerying(false)
    }
  }

  return (
    <div className="space-y-6">
      {/* Architecture Status */}
      <div className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">{t('ext.title')}</h2>
            <p className="text-xs text-slate-500">{t('ext.subtitle')}</p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {status && (
              <StatusBadge
                status={status.memory_backend === 'hy_memory_sdk' ? 'valid' : 'active'}
                label={`${t('ext.memoryBackend')}: ${status.memory_backend}`}
                size="md"
              />
            )}
            <button
              type="button"
              onClick={() => void loadAll()}
              className="rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-50"
              aria-label={t('common.refresh')}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} />
            </button>
          </div>
        </div>

        {status && (
          <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-3">
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-700">{t('ext.connectors')}</p>
              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                {status.connectors.map((c, idx) => (
                  <li key={idx} className="font-mono">
                    {String(c.platform ?? c.key ?? JSON.stringify(c))} ({String(c.mode ?? 'default')})
                  </li>
                ))}
              </ul>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-700">{t('ext.plugins')}</p>
              <p className="mt-2 text-xs text-slate-600">
                LLM: <span className="font-mono">{status.llm_adapters.join(', ')}</span>
              </p>
              <p className="mt-1 text-xs text-slate-600">
                Notify: <span className="font-mono">{status.notification_channels.join(', ')}</span>
              </p>
            </div>
            <div className="rounded-lg border border-slate-100 bg-slate-50 p-3.5">
              <p className="text-xs font-semibold text-slate-700">
                {t('ext.skills', { count: status.skills.length })}
              </p>
              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                {status.skills.map((sk) => (
                  <li key={sk.name}>
                    <span className="font-mono font-semibold text-slate-800">{sk.name}</span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        )}
      </div>

      {/* Two-Column: Memory Inspector & Assistant Query Sandbox */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Memory Inspector */}
        <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <BrainCircuit className="h-4 w-4 text-[#FF2442]" />
            {t('ext.inspectorTitle')}
          </h3>

          <form onSubmit={handleRemember} className="mt-4 space-y-3">
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-2 xl:grid-cols-4">
              <div className="col-span-2 sm:col-span-1">
                <label className="block text-[11px] font-semibold text-slate-600">{t('ext.userId')}</label>
                <div className="mt-1 flex gap-1.5">
                  <input
                    type="text"
                    value={userId}
                    onChange={(e) => setUserId(e.target.value)}
                    onBlur={commitUserId}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault()
                        commitUserId()
                      }
                    }}
                    className="w-full min-w-0 flex-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    onClick={() => {
                      const normalized = userId.trim() || 'default_user'
                      setUserId(normalized)
                      setLoadedUserId(normalized)
                      void loadAll(normalized)
                    }}
                    className="shrink-0 whitespace-nowrap rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
                  >
                    {t('ext.load')}
                  </button>
                </div>
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600">{t('ext.scene')}</label>
                <Select
                  ariaLabel={t('ext.scene')}
                  value={scene}
                  onChange={(val) => setScene(val as MemoryScene)}
                  size="sm"
                  className="mt-1 w-full"
                  options={[
                    { value: 'chat', label: 'chat' },
                    { value: 'working', label: 'working' },
                    { value: 'coding', label: 'coding' },
                  ]}
                />
              </div>
              <div>
                <label className="block text-[11px] font-semibold text-slate-600">{t('ext.layer')}</label>
                <Select
                  ariaLabel={t('ext.layer')}
                  value={layer}
                  onChange={(val) => setLayer(val as ChatMemoryLayer)}
                  size="sm"
                  className="mt-1 w-full"
                  options={MEMORY_LAYERS.map((l) => ({ value: l, label: l }))}
                />
              </div>
              <div className="col-span-2 sm:col-span-1">
                <label className="block text-[11px] font-semibold text-slate-600">{t('ext.mode')}</label>
                <Select
                  ariaLabel={t('ext.mode')}
                  value={mode}
                  onChange={(val) => setMode(val as MemoryMode)}
                  size="sm"
                  className="mt-1 w-full"
                  options={[
                    { value: 'lite', label: 'lite' },
                    { value: 'pro', label: 'pro' },
                    { value: 'ultra', label: 'ultra' },
                  ]}
                />
              </div>
            </div>

            <div className="flex gap-2">
              <input
                type="text"
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder={t('ext.memPlaceholder')}
                className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
              />
              <button
                type="submit"
                disabled={savingMemory}
                className="shrink-0 whitespace-nowrap rounded-lg bg-[#0F172A] px-3.5 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
              >
                {savingMemory ? t('common.saving') : t('ext.remember')}
              </button>
            </div>
          </form>

          <div className="mt-4 max-h-72 space-y-2 overflow-y-auto">
            {memories.length === 0 ? (
              <p className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-xs text-slate-500">
                {t('ext.noMemories', { user: loadedUserId, scene })}
              </p>
            ) : (
              memories.map((m) => (
                <div key={m.id} className="rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="rounded bg-white px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-700 shadow-sm">
                      {m.layer} · {m.mode}
                    </span>
                    <span className="text-[11px] text-slate-400">{formatDateTime(m.created_at, locale)}</span>
                  </div>
                  <p className="mt-1.5 text-slate-800">{m.content}</p>
                </div>
              ))
            )}
          </div>
        </section>

        {/* Assistant Query Sandbox */}
        <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm sm:p-5">
          <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Bot className="h-4 w-4 text-[#FF2442]" />
            {t('ext.sandboxTitle')}
          </h3>
          <p className="mt-1 text-xs text-slate-500">{t('ext.sandboxDesc')}</p>

          <form onSubmit={handleAssistantQuery} className="mt-4 flex gap-2">
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t('ext.queryPlaceholder')}
              className="min-w-0 flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:border-[#FF2442] focus:outline-none"
            />
            <button
              type="submit"
              disabled={querying}
              className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white hover:bg-[#E11D38] disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {querying ? t('ext.asking') : t('ext.ask')}
            </button>
          </form>

          {queryResult ? (
            <div className="mt-4 space-y-3">
              <div className="rounded-xl border border-[#FFE4E6] bg-[#FFF1F2]/40 p-4">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold uppercase tracking-wider text-[#BE123C]">
                    {t('ext.answerTitle')}
                  </span>
                  {queryResult.skill_used && (
                    <span className="rounded-full bg-white px-2.5 py-0.5 font-mono text-[11px] font-semibold text-slate-700 shadow-sm">
                      {t('ext.skillUsed')}: {queryResult.skill_used}
                    </span>
                  )}
                </div>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-800">
                  {queryResult.answer}
                </p>
              </div>

              <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
                <p className="text-xs font-semibold text-slate-700">
                  {t('ext.recalled', { count: queryResult.recalled_memories.length })}
                </p>
                <pre className="mt-1.5 max-h-40 overflow-auto font-mono text-[11px] text-slate-600">
                  {JSON.stringify(queryResult.recalled_memories, null, 2)}
                </pre>
              </div>
            </div>
          ) : (
            <div className="mt-6 rounded-lg border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
              {t('ext.sandboxEmpty')}
            </div>
          )}
        </section>
      </div>
    </div>
  )
}
