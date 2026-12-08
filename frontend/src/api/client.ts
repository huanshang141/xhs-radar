import type {
  AssistantQueryRequest,
  AssistantQueryResponse,
  AppLocale,
  AppSettingsOut,
  BlocklistSettingsOut,
  BlocklistSettingsPayload,
  ChannelCreate,
  ChannelOut,
  ChannelTestResponse,
  ChannelUpdate,
  ConfigBundle,
  ConfigImportRequest,
  ConfigImportResultOut,
  ConfigSectionName,
  CrawlRunOut,
  CredentialCreate,
  CredentialUpdate,
  CredentialVerifyResponse,
  CronPreviewRequest,
  CronPreviewResponse,
  DeleteResponse,
  ExtensionsStatusOut,
  HealthOut,
  LLMProviderCreate,
  LLMProviderOut,
  LLMProviderUpdate,
  LLMTestResponse,
  LLMUsageAnalyticsOut,
  MemoryCreateRequest,
  MemoryListResponse,
  MemoryRecordOut,
  NoteDetailResponse,
  NotesListResponse,
  OverviewOut,
  PlatformCredentialOut,
  PromptPreviewRequest,
  PromptPreviewResponse,
  SystemAlertOut,
  PromptSettingsOut,
  PromptSettingsUpdate,
  PromptVersionOut,
  ReportDispatchRequest,
  ReportDispatchResponse,
  ReportGenerateRequest,
  ReportOut,
  ReportTaskOut,
  RiskControlSettingsOut,
  RiskControlSettingsPayload,
  ScheduleJobCreate,
  ScheduleJobOut,
  ScheduleJobUpdate,
  ScheduleRunResponse,
  TopicCreate,
  TopicOut,
  TopicRunResponse,
  TopicUpdate,
  TrendsResponse,
  XhsQrSessionOut,
} from '../types/api'

export class ApiError extends Error {
  status: number
  detail: string

  constructor(status: number, detail: string) {
    super(detail)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  const text = await response.text()
  if (!text) {
    return `Request failed with HTTP ${response.status}`
  }
  try {
    const parsed = JSON.parse(text) as { detail?: unknown; message?: string }
    if (typeof parsed.detail === 'string') {
      return parsed.detail
    }
    if (Array.isArray(parsed.detail)) {
      return parsed.detail
        .map((item) => {
          if (typeof item === 'string') return item
          if (item && typeof item === 'object' && 'msg' in item) {
            const loc = Array.isArray((item as { loc?: unknown[] }).loc)
              ? (item as { loc: unknown[] }).loc.join('.')
              : ''
            return loc ? `${loc}: ${(item as { msg: string }).msg}` : String((item as { msg: string }).msg)
          }
          return JSON.stringify(item)
        })
        .join('; ')
    }
    if (parsed.detail && typeof parsed.detail === 'object') {
      return JSON.stringify(parsed.detail)
    }
    if (typeof parsed.message === 'string') {
      return parsed.message
    }
  } catch {
    // non-JSON response
  }
  return text.slice(0, 300)
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const headers = new Headers(init?.headers)
  if (init?.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }

  let response: Response
  try {
    response = await fetch(url, {
      ...init,
      headers,
    })
  } catch (err) {
    const msg = err instanceof Error ? err.message : 'Network error'
    throw new ApiError(0, `Network error: ${msg}`)
  }

  if (!response.ok) {
    const detail = await parseErrorDetail(response)
    throw new ApiError(response.status, detail)
  }

  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

function buildQuery(params: Record<string, string | number | boolean | null | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, val] of Object.entries(params)) {
    if (val !== undefined && val !== null && val !== '') {
      search.set(key, String(val))
    }
  }
  const qs = search.toString()
  return qs ? `?${qs}` : ''
}

export const api = {
  // Health & Overview
  getHealth: () => request<HealthOut>('/healthz'),
  getSystemAlerts: () => request<SystemAlertOut[]>('/api/v1/alerts'),
  getOverview: () => request<OverviewOut>('/api/v1/overview'),
  getLlmUsage: (days = 30) =>
    request<LLMUsageAnalyticsOut>(`/api/v1/overview/llm-usage${buildQuery({ days })}`),

  // Topics & Crawl Runs
  listTopics: () => request<TopicOut[]>('/api/v1/topics'),
  createTopic: (body: TopicCreate) =>
    request<TopicOut>('/api/v1/topics', { method: 'POST', body: JSON.stringify(body) }),
  updateTopic: (topicId: number, body: TopicUpdate) =>
    request<TopicOut>(`/api/v1/topics/${topicId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteTopic: (topicId: number) =>
    request<DeleteResponse>(`/api/v1/topics/${topicId}`, { method: 'DELETE' }),
  runTopic: (topicId: number) =>
    request<TopicRunResponse>(`/api/v1/topics/${topicId}/run`, { method: 'POST' }),
  listRuns: (params?: { topic_id?: number; limit?: number }) =>
    request<CrawlRunOut[]>(`/api/v1/runs${buildQuery(params ?? {})}`),

  // Platform Credentials
  listCredentials: () => request<PlatformCredentialOut[]>('/api/v1/credentials'),
  createCredential: (body: CredentialCreate) =>
    request<PlatformCredentialOut>('/api/v1/credentials', { method: 'POST', body: JSON.stringify(body) }),
  updateCredential: (credId: number, body: CredentialUpdate) =>
    request<PlatformCredentialOut>(`/api/v1/credentials/${credId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteCredential: (credId: number) =>
    request<DeleteResponse>(`/api/v1/credentials/${credId}`, { method: 'DELETE' }),
  verifyCredential: (credId: number) =>
    request<CredentialVerifyResponse>(`/api/v1/credentials/${credId}/verify`, { method: 'POST' }),
  startXhsQrLogin: (name?: string) =>
    request<XhsQrSessionOut>('/api/v1/credentials/xhs/qr/start', {
      method: 'POST',
      body: JSON.stringify({ name: name || null }),
    }),
  pollXhsQrLogin: (sessionId: string) =>
    request<XhsQrSessionOut>(`/api/v1/credentials/xhs/qr/${sessionId}/status`),
  cancelXhsQrLogin: (sessionId: string) =>
    request<DeleteResponse>(`/api/v1/credentials/xhs/qr/${sessionId}`, { method: 'DELETE' }),

  // LLM Providers
  listProviders: () => request<LLMProviderOut[]>('/api/v1/providers'),
  createProvider: (body: LLMProviderCreate) =>
    request<LLMProviderOut>('/api/v1/providers', { method: 'POST', body: JSON.stringify(body) }),
  updateProvider: (providerId: number, body: LLMProviderUpdate) =>
    request<LLMProviderOut>(`/api/v1/providers/${providerId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  activateProvider: (providerId: number) =>
    request<LLMProviderOut>(`/api/v1/providers/${providerId}/activate`, { method: 'POST' }),
  testProvider: (providerId: number) =>
    request<LLMTestResponse>(`/api/v1/providers/${providerId}/test`, { method: 'POST' }),
  deleteProvider: (providerId: number) =>
    request<DeleteResponse>(`/api/v1/providers/${providerId}`, { method: 'DELETE' }),

  // Notification Channels
  listChannels: () => request<ChannelOut[]>('/api/v1/channels'),
  createChannel: (body: ChannelCreate) =>
    request<ChannelOut>('/api/v1/channels', { method: 'POST', body: JSON.stringify(body) }),
  updateChannel: (channelId: number, body: ChannelUpdate) =>
    request<ChannelOut>(`/api/v1/channels/${channelId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  testChannel: (channelId: number, dryRun = true) =>
    request<ChannelTestResponse>(`/api/v1/channels/${channelId}/test`, {
      method: 'POST',
      body: JSON.stringify({ dry_run: dryRun }),
    }),
  deleteChannel: (channelId: number) =>
    request<DeleteResponse>(`/api/v1/channels/${channelId}`, { method: 'DELETE' }),

  // Deduplicated Notes
  listNotes: (params?: {
    topic_id?: number | string
    q?: string
    reported?: boolean | string
    min_heat?: number | string
    sort?: 'heat' | 'recent' | 'published_desc' | 'published_asc' | 'seen_desc' | 'seen_asc'
    limit?: number
    offset?: number
  }) => request<NotesListResponse>(`/api/v1/notes${buildQuery(params ?? {})}`),
  getNoteDetail: (noteId: number) => request<NoteDetailResponse>(`/api/v1/notes/${noteId}`),
  getNoteByPlatformId: (platformNoteId: string, platform = 'xiaohongshu') =>
    request<NoteDetailResponse>(
      `/api/v1/notes/by-platform/${encodeURIComponent(platformNoteId)}${buildQuery({ platform })}`,
    ),
  refreshNote: (noteId: number, forceImages = false) =>
    request<NoteDetailResponse>(
      `/api/v1/notes/${noteId}/refresh${buildQuery({ force_images: forceImages })}`,
      { method: 'POST' },
    ),

  // Heat Trend Analytics
  getTrends: (params?: { topic_id?: number | string; days?: number; bucket?: 'day' | 'hour' }) =>
    request<TrendsResponse>(`/api/v1/trends${buildQuery(params ?? {})}`),

  // Periodic Reports
  listReports: (params?: { topic_id?: number | string; limit?: number }) =>
    request<ReportOut[]>(`/api/v1/reports${buildQuery(params ?? {})}`),
  getReportDetail: (reportId: number) => request<ReportOut>(`/api/v1/reports/${reportId}`),
  generateReport: (body: ReportGenerateRequest) =>
    request<ReportOut>('/api/v1/reports/generate', { method: 'POST', body: JSON.stringify(body) }),
  generateReportAsync: (body: ReportGenerateRequest) =>
    request<ReportTaskOut>('/api/v1/reports/generate-async', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  listReportTasks: (limit = 50) =>
    request<ReportTaskOut[]>(`/api/v1/reports/tasks${buildQuery({ limit })}`),
  getReportTask: (taskId: number) => request<ReportTaskOut>(`/api/v1/reports/tasks/${taskId}`),
  dispatchReport: (reportId: number, body: ReportDispatchRequest) =>
    request<ReportDispatchResponse>(`/api/v1/reports/${reportId}/dispatch`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Extensions & Hy-Memory
  getExtensionsStatus: () => request<ExtensionsStatusOut>('/api/v1/extensions/status'),
  listMemories: (params?: { user_id?: string; scene?: string; limit?: number }) =>
    request<MemoryListResponse>(`/api/v1/extensions/memories${buildQuery(params ?? {})}`),
  createMemory: (body: MemoryCreateRequest) =>
    request<MemoryRecordOut>('/api/v1/extensions/memories', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  queryAssistant: (body: AssistantQueryRequest) =>
    request<AssistantQueryResponse>('/api/v1/extensions/assistant/query', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // App Settings & Prompt Configuration
  getAppSettings: () => request<AppSettingsOut>('/api/v1/settings/app'),
  updateAppSettings: (locale: AppLocale) =>
    request<AppSettingsOut>('/api/v1/settings/app', {
      method: 'PATCH',
      body: JSON.stringify({ locale }),
    }),
  getPromptSettings: () => request<PromptSettingsOut>('/api/v1/settings/prompts'),
  updatePromptSettings: (body: PromptSettingsUpdate) =>
    request<PromptSettingsOut>('/api/v1/settings/prompts', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  listPromptVersions: () => request<PromptVersionOut[]>('/api/v1/settings/prompts/versions'),
  activatePromptVersion: (versionId: number) =>
    request<PromptSettingsOut>(`/api/v1/settings/prompts/versions/${versionId}/activate`, {
      method: 'POST',
    }),
  deletePromptVersion: (versionId: number) =>
    request<DeleteResponse>(`/api/v1/settings/prompts/versions/${versionId}`, {
      method: 'DELETE',
    }),
  resetPromptSettings: () =>
    request<PromptSettingsOut>('/api/v1/settings/prompts/reset', { method: 'POST' }),
  previewPrompt: (body: PromptPreviewRequest) =>
    request<PromptPreviewResponse>('/api/v1/settings/prompts/preview', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Decoupled Schedule Jobs & Cron Preview
  listSchedules: (params?: { topic_id?: number | string; job_type?: string; enabled?: boolean }) =>
    request<ScheduleJobOut[]>(`/api/v1/schedules${buildQuery(params ?? {})}`),
  createSchedule: (body: ScheduleJobCreate) =>
    request<ScheduleJobOut>('/api/v1/schedules', { method: 'POST', body: JSON.stringify(body) }),
  updateSchedule: (jobId: number, body: ScheduleJobUpdate) =>
    request<ScheduleJobOut>(`/api/v1/schedules/${jobId}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  deleteSchedule: (jobId: number) =>
    request<DeleteResponse>(`/api/v1/schedules/${jobId}`, { method: 'DELETE' }),
  runSchedule: (jobId: number) =>
    request<ScheduleRunResponse>(`/api/v1/schedules/${jobId}/run`, { method: 'POST' }),
  previewCron: (body: CronPreviewRequest) =>
    request<CronPreviewResponse>('/api/v1/schedules/preview-cron', {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  // Crawl Risk Control & Cooldown
  getRiskControlSettings: () => request<RiskControlSettingsOut>('/api/v1/settings/risk-control'),
  updateRiskControlSettings: (body: RiskControlSettingsPayload) =>
    request<RiskControlSettingsOut>('/api/v1/settings/risk-control', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  clearRiskControlCooldown: () =>
    request<RiskControlSettingsOut>('/api/v1/settings/risk-control/clear-cooldown', {
      method: 'POST',
    }),

  // Content Blocklist
  getBlocklist: () => request<BlocklistSettingsOut>('/api/v1/settings/blocklist'),
  updateBlocklist: (body: BlocklistSettingsPayload) =>
    request<BlocklistSettingsOut>('/api/v1/settings/blocklist', {
      method: 'PUT',
      body: JSON.stringify(body),
    }),
  addBlockedAuthor: (author: string) =>
    request<BlocklistSettingsOut>('/api/v1/settings/blocklist/authors', {
      method: 'POST',
      body: JSON.stringify({ author }),
    }),

  // Configuration Import / Export
  exportConfig: (sections?: ConfigSectionName[]) =>
    request<ConfigBundle>(
      `/api/v1/settings/export${sections && sections.length > 0 ? buildQuery({ sections: sections.join(',') }) : ''}`,
    ),
  exportStarterConfig: () => request<ConfigBundle>('/api/v1/settings/export/starter'),
  importConfig: (body: ConfigImportRequest) =>
    request<ConfigImportResultOut>('/api/v1/settings/import', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
}

export function getErrorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.detail
  if (err instanceof Error) return err.message
  return 'Unexpected error occurred'
}
