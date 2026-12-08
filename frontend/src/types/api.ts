export interface HealthOut {
  status: string
  db: string
  scheduler: 'running' | 'disabled' | string
  version: string
}

export interface DeleteResponse {
  deleted: boolean
  id: number
}

export type ConnectorMode = 'live_api' | 'fixture' | 'rss_stub'
export type SearchSort = 'general' | 'time_descending' | 'popularity_descending'
export type ReportSortBy = 'heat' | 'recent'
export type AuthType = 'cookie' | 'curl' | 'playwright_storage' | 'api_token' | 'qr_login'
export type CredentialStatus = 'unverified' | 'valid' | 'expired' | 'rate_limited' | 'error'
export type LLMProviderType = 'openai_compat' | 'anthropic_compat'
export type ChannelType = 'email_smtp' | 'webhook'
export type WebhookFormat = 'generic' | 'feishu' | 'dingtalk' | 'wecom' | 'slack'
export type RunStatus = 'running' | 'success' | 'partial' | 'failed'
export type DispatchStatus = 'pending' | 'dispatched' | 'partial_failed' | 'failed'
export type MemoryScene = 'chat' | 'working' | 'coding'
export type MemoryMode = 'lite' | 'pro' | 'ultra'
export type ChatMemoryLayer =
  | 'L0_BASIC_INFO'
  | 'L1_RAW'
  | 'L2_FACT'
  | 'L3_SUMMARY'
  | 'L4_IDENTITY'
  | 'L5_KNOWLEDGE'
  | 'L6_SCHEMA'
  | 'L7_INTENTION'

export interface TopicCreate {
  name: string
  platform?: string
  keywords: string[]
  connector_mode?: ConnectorMode
  schedule_cron?: string | null
  schedule_interval_minutes?: number | null
  max_notes_per_run?: number
  search_sort?: SearchSort
  max_note_age_days?: number | null
  report_sort_by?: ReportSortBy
  report_schedule_cron?: string | null
  custom_prompt?: string | null
  enabled?: boolean
}

export type TopicUpdate = Partial<TopicCreate>

export interface TopicOut {
  id: number
  name: string
  platform: string
  keywords: string[]
  connector_mode: ConnectorMode | string
  schedule_cron: string | null
  schedule_interval_minutes: number | null
  max_notes_per_run: number
  search_sort?: SearchSort | string
  max_note_age_days?: number | null
  report_sort_by?: ReportSortBy | string
  report_schedule_cron: string | null
  custom_prompt?: string | null
  enabled: boolean
  last_run_at: string | null
  next_run_at: string | null
  note_count: number
  schedule_count?: number
  created_at: string
  updated_at: string
}

export interface CrawlRunOut {
  id: number
  topic_id: number
  topic_name?: string | null
  platform: string
  trigger_type: 'manual' | 'scheduled' | string
  status: RunStatus | string
  notes_fetched: number
  notes_new: number
  notes_updated: number
  error_message: string | null
  started_at: string
  finished_at: string | null
}

export interface TopicRunResponse {
  run: CrawlRunOut
  new_notes: number
  updated_notes: number
}

export interface CredentialCreate {
  name: string
  platform?: string
  auth_type?: AuthType
  raw_input?: string | null
  cookie_str?: string | null
  headers_json?: Record<string, string>
  is_active?: boolean
}

export interface CredentialUpdate {
  name?: string
  platform?: string
  auth_type?: AuthType
  raw_input?: string | null
  cookie_str?: string | null
  headers_json?: Record<string, string>
  is_active?: boolean
}

export interface PlatformCredentialOut {
  id: number
  name: string
  platform: string
  auth_type: AuthType | string
  cookie_preview: string
  header_keys: string[]
  is_active: boolean
  status: CredentialStatus | string
  last_verified_at: string | null
  last_error: string | null
  created_at: string
  updated_at: string
}

export interface CredentialVerifyResponse {
  credential: PlatformCredentialOut
  valid: boolean
  status: CredentialStatus | string
  message: string
  details: Record<string, unknown>
}

export interface LLMProviderCreate {
  name: string
  provider_type?: LLMProviderType
  base_url: string
  api_key: string
  model: string
  temperature?: number
  max_tokens?: number
  timeout_seconds?: number
  is_active?: boolean
}

export interface LLMProviderUpdate {
  name?: string
  provider_type?: LLMProviderType
  base_url?: string
  api_key?: string
  model?: string
  temperature?: number
  max_tokens?: number
  timeout_seconds?: number
  is_active?: boolean
}

export interface LLMProviderOut {
  id: number
  name: string
  provider_type: LLMProviderType | string
  base_url: string
  api_key_masked: string
  model: string
  temperature: number
  max_tokens: number
  timeout_seconds?: number
  is_active: boolean
  last_tested_at: string | null
  last_test_status: string | null
  created_at: string
  updated_at: string
}

export interface LLMTestResponse {
  ok: boolean
  latency_ms: number
  model: string
  reply_preview: string | null
  error: string | null
}

export interface ChannelCreate {
  name: string
  channel_type: ChannelType
  webhook_format?: WebhookFormat | null
  config_json: Record<string, unknown>
  enabled?: boolean
}

export interface ChannelUpdate {
  name?: string
  channel_type?: ChannelType
  webhook_format?: WebhookFormat | null
  config_json?: Record<string, unknown>
  enabled?: boolean
}

export interface ChannelOut {
  id: number
  name: string
  channel_type: ChannelType | string
  webhook_format: WebhookFormat | string | null
  config_masked: Record<string, unknown>
  enabled: boolean
  last_sent_at: string | null
  last_error: string | null
  created_at: string
  updated_at: string
}

export interface ChannelTestResponse {
  ok: boolean
  dry_run: boolean
  channel_type: string
  preview: Record<string, unknown> | null
  error: string | null
}

export interface NoteImageOut {
  index: number
  url: string
  mime_type: string
  size_bytes: number
  source_url?: string | null
}

export interface NoteOut {
  id: number
  platform: string
  platform_note_id: string
  primary_topic_id: number | null
  topic_ids: number[]
  matched_keywords: string[]
  title: string
  content: string
  note_type: 'normal' | 'video' | string
  author_id: string | null
  author_name: string | null
  note_url: string
  cover_url: string | null
  image_urls: string[]
  local_images: NoteImageOut[]
  top_comments?: Array<{
    author?: string
    content: string
    likes?: number
    time?: string | null
  }>
  tags: string[]
  published_at: string | null
  latest_likes: number
  latest_collects: number
  latest_comments: number
  latest_shares: number
  latest_heat_score: number
  heat_delta: number
  first_seen_at: string
  last_seen_at: string
  last_reported_at: string | null
}

export interface NoteSnapshotOut {
  id: number
  note_id: number
  crawl_run_id: number | null
  keyword: string | null
  likes: number
  collects: number
  comments: number
  shares: number
  heat_score: number
  captured_at: string
}

export interface NotesListResponse {
  items: NoteOut[]
  total: number
  limit: number
  offset: number
}

export interface NoteDetailResponse {
  note: NoteOut
  snapshots: NoteSnapshotOut[]
}

export interface TrendSeriesPoint {
  bucket: string
  note_count: number
  snapshot_count: number
  avg_heat_score: number
  max_heat_score: number
  total_engagement: number
}

export interface KeywordBreakdownItem {
  keyword: string
  note_count: number
  avg_heat_score: number
  max_heat_score: number
}

export interface TrendSummaryMetrics {
  total_notes: number
  avg_heat_score: number
  top_heat_score: number
  avg_heat_delta: number
}

export interface TrendsResponse {
  series: TrendSeriesPoint[]
  keyword_breakdown: KeywordBreakdownItem[]
  rising_notes: NoteOut[]
  summary_metrics: TrendSummaryMetrics
}

export interface UserInterestHighlight {
  title: string
  note_id: string
  note_url: string
  why_relevant: string
  sentiment: 'positive' | 'neutral' | 'negative' | string
  relevance_score: number
}

export interface ReportAnalysisMeta {
  include_images_requested?: boolean
  images_sent_count?: number
  images_resized_count?: number
  images_total_bytes?: number
  notes_with_images_count?: number
  degraded_text_only?: boolean
  degraded_reason?: string
  llm_usage?: {
    prompt_tokens?: number
    completion_tokens?: number
    total_tokens?: number
  } | null
}

export interface ReportStructuredJson {
  executive_summary?: string
  key_insights?: string[]
  user_interest_highlights?: UserInterestHighlight[]
  overall_sentiment?: string
  recommended_actions?: string[]
  analysis_meta?: ReportAnalysisMeta
  [key: string]: unknown
}

export interface ReportItemOut {
  note_id: number
  title: string
  note_url: string
  heat_score: number
  rank: number
  reason: string | null
}

export interface ReportOut {
  id: number
  topic_id: number | null
  topic_name?: string | null
  title: string
  period_start: string
  period_end: string
  llm_provider_name: string | null
  llm_model: string | null
  prompt_version_id?: number | null
  prompt_version_label?: string | null
  summary_markdown: string
  structured_json: ReportStructuredJson
  note_count: number
  dispatch_status: DispatchStatus | string
  dispatch_log: Array<Record<string, unknown>>
  items?: ReportItemOut[]
  created_at: string
}

export interface ReportGenerateRequest {
  topic_id?: number | null
  days?: number
  include_already_reported?: boolean
  include_images?: boolean
  include_comments?: boolean
  channel_ids?: number[] | null
  dry_run?: boolean
  allow_extractive_fallback?: boolean
  custom_prompt_override?: string | null
}

export interface ReportDispatchRequest {
  channel_ids?: number[] | null
  dry_run?: boolean
}

export interface ReportDispatchResponse {
  report: ReportOut
  results: Array<Record<string, unknown>>
}

export interface ReportTaskOut {
  id: number
  topic_id: number | null
  topic_name: string
  status: 'queued' | 'running' | 'completed' | 'failed' | string
  stage: string
  progress: number
  message: string | null
  days: number
  include_already_reported: boolean
  include_images?: boolean
  include_comments?: boolean
  dry_run: boolean
  allow_extractive_fallback: boolean
  report_id: number | null
  note_count: number
  llm_provider_name: string | null
  llm_model: string | null
  error_message: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  updated_at: string
}

export interface OverviewOut {
  total_notes: number
  active_topics: number
  total_runs: number
  total_reports: number
  avg_heat_score: number
  recent_runs: CrawlRunOut[]
  top_notes: NoteOut[]
  active_llm: LLMProviderOut | null
  active_credential: PlatformCredentialOut | null
}

export interface AssistantSkillOut {
  name: string
  description: string
  input_schema: Record<string, unknown>
}

export interface ExtensionsStatusOut {
  connectors: Array<Record<string, unknown>>
  llm_adapters: string[]
  notification_channels: string[]
  memory_backend: 'hy_memory_sdk' | 'local_sqlite' | string
  memory_modes: string[]
  scenes: string[]
  skills: AssistantSkillOut[]
}

export interface MemoryRecordOut {
  id: number
  user_id: string
  scene: MemoryScene | string
  layer: ChatMemoryLayer | string
  mode: MemoryMode | string
  content: string
  metadata: Record<string, unknown>
  expires_at: string | null
  created_at: string
}

export interface MemoryListResponse {
  items: MemoryRecordOut[]
}

export interface MemoryCreateRequest {
  user_id?: string
  content: string
  scene?: MemoryScene
  layer?: string
  mode?: MemoryMode
  metadata?: Record<string, unknown>
  expires_at?: string | null
}

export interface AssistantQueryRequest {
  query: string
  user_id?: string
  scene?: MemoryScene
}

export interface AssistantQueryResponse {
  answer: string
  skill_used: string | null
  recalled_memories: Array<Record<string, unknown>>
  result: Record<string, unknown>
}

export type AppLocale = 'zh-CN' | 'en-US'

export interface AppSettingsOut {
  locale: AppLocale
  supported_locales: string[]
}

export interface PromptVariableOut {
  name: string
  label_zh: string
  label_en: string
  description_zh: string
  description_en: string
}

export interface PromptPresetOut {
  id: string
  name_zh: string
  name_en: string
  description_zh: string
  description_en: string
  system_prompt: string
  user_prompt_template: string
}

export interface PromptVersionOut {
  id: number
  scope: string
  topic_id?: number | null
  version: number
  name: string
  change_note?: string | null
  system_prompt: string
  user_prompt_template: string
  is_active: boolean
  created_at: string
}

export interface PromptSettingsOut {
  active_version_id?: number | null
  active_version: number
  active_version_name: string
  active_change_note?: string | null
  system_prompt: string
  user_prompt_template: string
  is_custom: boolean
  default_system_prompt: string
  default_user_prompt_template: string
  variables: PromptVariableOut[]
  presets: PromptPresetOut[]
  versions: PromptVersionOut[]
  updated_at: string | null
}

export interface PromptSettingsUpdate {
  system_prompt: string
  user_prompt_template: string
  name?: string | null
  change_note?: string | null
}

export type XhsQrStatus = 'pending' | 'scanned' | 'confirmed' | 'expired' | 'error'

export interface XhsQrSessionOut {
  session_id: string
  status: XhsQrStatus
  qr_image_data_url: string
  expires_in_seconds: number
  expires_at: string
  message: string
  nickname?: string | null
  credential_id?: number | null
  credential?: PlatformCredentialOut | null
}

export type ScheduleJobType = 'crawl' | 'report'
export type ScheduleTriggerType = 'interval' | 'cron'

export interface ScheduleJobCreate {
  name: string
  job_type: ScheduleJobType
  topic_id?: number | null
  topic_ids?: number[]
  trigger_type: ScheduleTriggerType
  interval_minutes?: number | null
  cron_expr?: string | null
  timezone?: string
  max_notes_per_run?: number | null
  report_days?: number
  include_already_reported?: boolean
  enabled?: boolean
}

export type ScheduleJobUpdate = Partial<ScheduleJobCreate>

export interface ScheduleJobOut {
  id: number
  name: string
  job_type: ScheduleJobType | string
  topic_id: number | null
  topic_name?: string | null
  topic_ids?: number[]
  topic_names?: string[]
  trigger_type: ScheduleTriggerType | string
  interval_minutes: number | null
  cron_expr: string | null
  timezone: string
  max_notes_per_run: number | null
  report_days: number
  include_already_reported: boolean
  enabled: boolean
  human_schedule_zh: string
  human_schedule_en: string
  last_run_at: string | null
  next_run_at: string | null
  last_status: string | null
  last_error: string | null
  created_at: string
  updated_at: string
}

export interface ScheduleRunResponse {
  job: ScheduleJobOut
  detail: Record<string, unknown>
}

export interface CronPreviewRequest {
  cron_expr: string
  timezone?: string
  count?: number
}

export interface CronPreviewResponse {
  valid: boolean
  cron_expr: string
  timezone: string
  description_zh: string
  description_en: string
  next_runs: string[]
  error?: string | null
}

export interface PromptPreviewRequest {
  system_prompt?: string | null
  user_prompt_template?: string | null
  topic_id?: number | null
  topic_custom_prompt?: string | null
  custom_prompt_override?: string | null
  days?: number
}

export interface PromptPreviewResponse {
  system_prompt: string
  user_prompt: string
  sample_note_count: number
  used_real_notes: boolean
}

export interface RiskControlSettingsPayload {
  enabled: boolean
  keyword_delay_min_sec: number
  keyword_delay_max_sec: number
  detail_delay_min_sec: number
  detail_delay_max_sec: number
  max_detail_fetches_per_run: number
  inter_topic_cooldown_sec: number
  rate_limit_cooldown_minutes: number
  schedule_jitter_seconds: number
  skip_existing_detail_fetch: boolean
}

export interface RiskControlPresetOut {
  id: string
  name_zh: string
  name_en: string
  description_zh: string
  description_en: string
  settings: RiskControlSettingsPayload
}

export interface RiskControlSettingsOut extends RiskControlSettingsPayload {
  cooldown_active: boolean
  cooldown_until: string | null
  cooldown_remaining_seconds: number
  last_trigger_reason: string | null
  last_trigger_at: string | null
  presets: RiskControlPresetOut[]
  updated_at: string | null
}

export type ConfigSectionName =
  | 'topics'
  | 'schedules'
  | 'prompts'
  | 'risk_control'
  | 'blocklist'
  | 'app_settings'

export interface BlocklistSettingsPayload {
  enabled: boolean
  blocked_authors: string[]
  blocked_keywords: string[]
}

export interface BlocklistSettingsOut extends BlocklistSettingsPayload {
  updated_at: string | null
}

export interface ConfigBundle {
  schema_version: number
  app: string
  exported_at?: string | null
  includes_secrets?: boolean
  sections: ConfigSectionName[]
  topics: Array<Record<string, unknown>>
  schedules: Array<Record<string, unknown>>
  prompts: Array<Record<string, unknown>>
  risk_control?: RiskControlSettingsPayload | null
  blocklist?: BlocklistSettingsPayload | null
  app_settings?: { locale: AppLocale } | null
}

export interface ConfigImportRequest {
  bundle: ConfigBundle
  conflict_strategy: 'merge_skip' | 'merge_overwrite'
  sections?: ConfigSectionName[]
  dry_run?: boolean
}

export interface ConfigImportSectionCounts {
  created: number
  updated: number
  skipped: number
}

export interface ConfigImportResultOut {
  ok: boolean
  dry_run: boolean
  conflict_strategy: string
  applied_sections: ConfigSectionName[]
  summary: Record<string, ConfigImportSectionCounts>
  warnings: string[]
}

export interface LLMUsageDailyOut {
  date: string
  reports: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
  images_sent: number
}

export interface LLMUsageModelOut {
  model: string
  reports: number
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
}

export interface LLMUsageAnalyticsOut {
  days: number
  total_reports: number
  reports_with_usage: number
  total_prompt_tokens: number
  total_completion_tokens: number
  total_tokens: number
  total_images_sent: number
  total_images_resized: number
  by_model: LLMUsageModelOut[]
  daily: LLMUsageDailyOut[]
}

export interface SystemAlertOut {
  id: string
  severity: 'error' | 'warning'
  category: string
  title: string
  message: string
  action_path: string
  occurred_at: string
}
