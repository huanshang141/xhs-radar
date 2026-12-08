import React, { useCallback, useEffect, useState } from 'react'
import {
  Bot,
  BrainCircuit,
  RefreshCw,
  Send,
} from 'lucide-react'
import { api, getErrorMessage } from '../../api/client'
import { Select } from '../../components/Select'
import { StatusBadge } from '../../components/StatusBadge'
import { useToast } from '../../components/ToastContext'
import { useI18n } from '../../i18n/I18nContext'
import type {
  AssistantQueryResponse,
  ChatMemoryLayer,
  ExtensionsStatusOut,
  MemoryMode,
  MemoryRecordOut,
  MemoryScene,
} from '../../types/api'
import { formatDateTime } from '../../utils/format'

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

/* ==================== TAB 5: ASSISTANT & HY-MEMORY ==================== */
export function ExtensionsTab() {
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

