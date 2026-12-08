import React, { useCallback, useEffect, useRef, useState } from 'react'
import {
  CheckCircle2,
  KeyRound,
  Plus,
  QrCode,
  RefreshCw,
  ShieldCheck,
  Trash2,
} from 'lucide-react'
import { api, getErrorMessage } from '../../api/client'
import { EmptyState } from '../../components/EmptyState'
import { Modal } from '../../components/Modal'
import { Select } from '../../components/Select'
import { StatusBadge } from '../../components/StatusBadge'
import { useToast } from '../../components/ToastContext'
import { useI18n } from '../../i18n/I18nContext'
import type {
  PlatformCredentialOut,
  XhsQrSessionOut,
} from '../../types/api'
import { formatDateTime } from '../../utils/format'

/* ==================== TAB 1: CREDENTIALS ==================== */
export function CredentialsTab() {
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
        </div>
      </Modal>
    </div>
  )
}

