import React, { useCallback, useEffect, useState } from 'react'
import {
  Bell,
  Pencil,
  Plus,
  Send,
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
  ChannelOut,
  ChannelType,
  WebhookFormat,
} from '../../types/api'
import { formatDateTime } from '../../utils/format'

/* ==================== TAB 4: NOTIFICATION CHANNELS ==================== */
type SmtpSecurity = 'ssl' | 'starttls' | 'none'

function resolveSmtpSecurity(cfg: Record<string, unknown>): SmtpSecurity {
  const port = Number(cfg.port ?? 587)
  if (cfg.use_ssl === true || (cfg.use_ssl === undefined && (port === 465 || port === 994))) {
    return 'ssl'
  }
  return cfg.use_tls !== false ? 'starttls' : 'none'
}

export function ChannelsTab() {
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
  const [smtpPort, setSmtpPort] = useState(465)
  const [smtpUsername, setSmtpUsername] = useState('')
  const [smtpPassword, setSmtpPassword] = useState('')
  const [smtpFrom, setSmtpFrom] = useState('')
  const [smtpTo, setSmtpTo] = useState('')
  const [smtpSecurity, setSmtpSecurity] = useState<SmtpSecurity>('ssl')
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
    setSmtpPort(465)
    setSmtpUsername('')
    setSmtpPassword('')
    setSmtpFrom('')
    setSmtpTo('')
    setSmtpSecurity('ssl')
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
    setSmtpSecurity(resolveSmtpSecurity(cfg))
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
            smtpSecurity !== resolveSmtpSecurity(prevCfg)

          if (smtpFieldsChanged || smtpPassword.trim()) {
            config_json = {
              host: smtpHost.trim(),
              port: Number(smtpPort),
              username: smtpUsername.trim(),
              ...(smtpPassword.trim() ? { password: smtpPassword.trim() } : {}),
              from_addr: smtpFrom.trim(),
              to_addrs: nextToList,
              use_ssl: smtpSecurity === 'ssl',
              use_tls: smtpSecurity === 'starttls',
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
                use_ssl: smtpSecurity === 'ssl',
                use_tls: smtpSecurity === 'starttls',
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
                    onChange={(e) => {
                      const nextPort = Number(e.target.value)
                      setSmtpPort(nextPort)
                      if (nextPort === 465 || nextPort === 994) {
                        setSmtpSecurity('ssl')
                      }
                    }}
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
              <div>
                <label className="block text-xs font-semibold text-slate-700">{t('chan.smtpSecurity')}</label>
                <Select
                  ariaLabel={t('chan.smtpSecurity')}
                  value={smtpSecurity}
                  onChange={(val) => {
                    const nextSec = val as SmtpSecurity
                    setSmtpSecurity(nextSec)
                    if (nextSec === 'ssl' && (smtpPort === 587 || smtpPort === 25)) {
                      setSmtpPort(465)
                    } else if (nextSec === 'starttls' && (smtpPort === 465 || smtpPort === 994)) {
                      setSmtpPort(587)
                    }
                  }}
                  className="mt-1 w-full"
                  options={[
                    { value: 'ssl', label: t('chan.smtpSecuritySsl') },
                    { value: 'starttls', label: t('chan.smtpSecurityStarttls') },
                    { value: 'none', label: t('chan.smtpSecurityNone') },
                  ]}
                />
                <p className="mt-1 text-[11px] text-slate-500">{t('chan.smtpSecurityHint')}</p>
              </div>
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

