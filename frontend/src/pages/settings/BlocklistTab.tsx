import { useCallback, useEffect, useState } from 'react'
import { Ban, Plus, Save, X } from 'lucide-react'
import { api, getErrorMessage } from '../../api/client'
import { useToast } from '../../components/ToastContext'
import { useI18n } from '../../i18n/I18nContext'
import type { BlocklistSettingsPayload } from '../../types/api'

export function BlocklistTab() {
  const { t } = useI18n()
  const { pushToast } = useToast()
  const [form, setForm] = useState<BlocklistSettingsPayload>({
    enabled: true,
    blocked_authors: [],
    blocked_keywords: [],
  })
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [authorInput, setAuthorInput] = useState('')
  const [keywordInput, setKeywordInput] = useState('')

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const res = await api.getBlocklist()
      setForm({
        enabled: res.enabled,
        blocked_authors: res.blocked_authors,
        blocked_keywords: res.blocked_keywords,
      })
    } catch (err) {
      pushToast({ title: t('common.loadFailed'), message: getErrorMessage(err), variant: 'error' })
    } finally {
      setLoading(false)
    }
  }, [pushToast, t])

  useEffect(() => {
    void load()
  }, [load])

  const addItem = (field: 'blocked_authors' | 'blocked_keywords', raw: string) => {
    const cleaned = raw.trim()
    if (!cleaned) return
    setForm((prev) => {
      const list = prev[field]
      if (list.some((x) => x.toLowerCase() === cleaned.toLowerCase())) return prev
      return { ...prev, [field]: [...list, cleaned] }
    })
  }

  const removeItem = (field: 'blocked_authors' | 'blocked_keywords', idx: number) => {
    setForm((prev) => ({
      ...prev,
      [field]: prev[field].filter((_, i) => i !== idx),
    }))
  }

  const handleSave = async () => {
    setSaving(true)
    try {
      const saved = await api.updateBlocklist(form)
      setForm({
        enabled: saved.enabled,
        blocked_authors: saved.blocked_authors,
        blocked_keywords: saved.blocked_keywords,
      })
      pushToast({ title: t('blocklist.saved'), variant: 'success' })
    } catch (err) {
      pushToast({ title: t('common.saveFailed'), message: getErrorMessage(err), variant: 'error' })
    } finally {
      setSaving(false)
    }
  }

  if (loading) {
    return <div className="h-64 animate-pulse rounded-xl border border-slate-200 bg-white" />
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-base font-semibold text-slate-900">{t('blocklist.title')}</h2>
          <p className="mt-1 text-xs text-slate-500">{t('blocklist.subtitle')}</p>
        </div>
        <button
          type="button"
          onClick={() => void handleSave()}
          disabled={saving}
          className="inline-flex items-center gap-1.5 self-start rounded-lg bg-[#FF2442] px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-[#E11D38] disabled:opacity-50"
        >
          <Save className="h-3.5 w-3.5" />
          {saving ? t('common.saving') : t('common.save')}
        </button>
      </div>

      <label className="flex items-center gap-2.5 rounded-xl border border-slate-200 bg-white p-4 text-sm font-medium text-slate-800 shadow-sm">
        <input
          type="checkbox"
          checked={form.enabled}
          onChange={(e) => setForm((prev) => ({ ...prev, enabled: e.target.checked }))}
          className="h-4 w-4 rounded border-slate-300 text-[#FF2442] focus:ring-[#FF2442]"
        />
        <span>{t('blocklist.enableLabel')}</span>
      </label>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* Blocked Authors */}
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <div className="flex items-center gap-2">
            <Ban className="h-4 w-4 text-rose-500" />
            <h3 className="text-sm font-semibold text-slate-900">{t('blocklist.authorsTitle')}</h3>
          </div>
          <p className="mt-1 text-xs text-slate-500">{t('blocklist.authorsHint')}</p>
          <div className="mt-3 flex gap-2">
            <input
              type="text"
              value={authorInput}
              onChange={(e) => setAuthorInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  addItem('blocked_authors', authorInput)
                  setAuthorInput('')
                }
              }}
              placeholder={t('blocklist.authorPlaceholder')}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-[#FF2442] focus:outline-none"
            />
            <button
              type="button"
              onClick={() => {
                addItem('blocked_authors', authorInput)
                setAuthorInput('')
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              <Plus className="h-3.5 w-3.5" />
              {t('common.add')}
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {form.blocked_authors.length === 0 ? (
              <span className="text-xs text-slate-400">{t('blocklist.emptyAuthors')}</span>
            ) : (
              form.blocked_authors.map((item, idx) => (
                <span
                  key={item}
                  className="inline-flex items-center gap-1 rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 text-xs font-medium text-rose-700"
                >
                  @{item}
                  <button
                    type="button"
                    onClick={() => removeItem('blocked_authors', idx)}
                    className="rounded-full p-0.5 hover:bg-rose-100"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))
            )}
          </div>
        </div>

        {/* Blocked Keywords */}
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <div className="flex items-center gap-2">
            <Ban className="h-4 w-4 text-amber-500" />
            <h3 className="text-sm font-semibold text-slate-900">{t('blocklist.keywordsTitle')}</h3>
          </div>
          <p className="mt-1 text-xs text-slate-500">{t('blocklist.keywordsHint')}</p>
          <div className="mt-3 flex gap-2">
            <input
              type="text"
              value={keywordInput}
              onChange={(e) => setKeywordInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault()
                  addItem('blocked_keywords', keywordInput)
                  setKeywordInput('')
                }
              }}
              placeholder={t('blocklist.keywordPlaceholder')}
              className="flex-1 rounded-lg border border-slate-300 px-3 py-1.5 text-xs focus:border-[#FF2442] focus:outline-none"
            />
            <button
              type="button"
              onClick={() => {
                addItem('blocked_keywords', keywordInput)
                setKeywordInput('')
              }}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-100"
            >
              <Plus className="h-3.5 w-3.5" />
              {t('common.add')}
            </button>
          </div>
          <div className="mt-3 flex flex-wrap gap-1.5">
            {form.blocked_keywords.length === 0 ? (
              <span className="text-xs text-slate-400">{t('blocklist.emptyKeywords')}</span>
            ) : (
              form.blocked_keywords.map((item, idx) => (
                <span
                  key={item}
                  className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-medium text-amber-800"
                >
                  {item}
                  <button
                    type="button"
                    onClick={() => removeItem('blocked_keywords', idx)}
                    className="rounded-full p-0.5 hover:bg-amber-100"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
