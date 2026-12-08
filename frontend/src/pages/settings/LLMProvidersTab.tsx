import React, { useCallback, useEffect, useState } from 'react'
import {
  Check,
  Cpu,
  Pencil,
  Play,
  Plus,
  Trash2,
} from 'lucide-react'
import { api, getErrorMessage } from '../../api/client'
import { EmptyState } from '../../components/EmptyState'
import { Modal } from '../../components/Modal'
import { StatusBadge } from '../../components/StatusBadge'
import { useToast } from '../../components/ToastContext'
import { useI18n } from '../../i18n/I18nContext'
import type {
  LLMProviderOut,
  LLMProviderType,
} from '../../types/api'

/* ==================== TAB 2: LLM PROVIDERS ==================== */
export function LLMProvidersTab() {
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
  const [maxTokens, setMaxTokens] = useState(4096)
  const [timeoutSeconds, setTimeoutSeconds] = useState(120)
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
    setMaxTokens(4096)
    setTimeoutSeconds(120)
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
    setTimeoutSeconds(p.timeout_seconds ?? 120)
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
          timeout_seconds: Number(timeoutSeconds),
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
          timeout_seconds: Number(timeoutSeconds),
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
                  API Key: {p.api_key_masked} · Temp: {p.temperature} · Max Tokens: {p.max_tokens} ·
                  Timeout: {p.timeout_seconds ?? 120}
                  {t('llm.timeoutUnit')}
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

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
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
            <div>
              <label className="block text-xs font-semibold text-slate-700">{t('llm.fieldTimeout')}</label>
              <input
                type="number"
                min={10}
                max={600}
                step={10}
                value={timeoutSeconds}
                onChange={(e) => setTimeoutSeconds(Number(e.target.value))}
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

