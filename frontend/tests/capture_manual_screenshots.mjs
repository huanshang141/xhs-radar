import { mkdirSync } from 'node:fs'
import { resolve } from 'node:path'
import { chromium } from 'playwright'

const APP_URL = (process.env.APP_URL || 'http://127.0.0.1:8011').replace(/\/+$/, '')
const OUT_DIR = resolve(process.cwd(), '../docs/images')

mkdirSync(OUT_DIR, { recursive: true })

async function apiJson(path, options = {}) {
  const res = await fetch(`${APP_URL}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  })
  const text = await res.text()
  let data = null
  try {
    data = text ? JSON.parse(text) : null
  } catch {
    data = text
  }
  if (!res.ok) {
    throw new Error(`API ${path} failed (${res.status}): ${JSON.stringify(data)}`)
  }
  return data
}

async function seedDemoData() {
  // 1. Ensure Simplified Chinese locale
  await apiJson('/api/v1/settings/app', {
    method: 'PATCH',
    body: JSON.stringify({ locale: 'zh-CN' }),
  })

  // 2. Synthetic Xiaohongshu credential (no real secret)
  await apiJson('/api/v1/credentials', {
    method: 'POST',
    body: JSON.stringify({
      name: '小红书 Web 端主账号会话',
      platform: 'xiaohongshu',
      auth_type: 'cookie',
      cookie_str: 'a1=demo192837465564738291; web_session=040069demo998877665544332211; webId=demo_web_id_01',
      is_active: true,
    }),
  })

  // 3. Synthetic DeepSeek & Claude LLM providers
  await apiJson('/api/v1/providers', {
    method: 'POST',
    body: JSON.stringify({
      name: 'DeepSeek V3 正式环境',
      provider_type: 'openai_compat',
      base_url: 'https://api.deepseek.com',
      api_key: 'sk-demo-deepseek-0000111122223333',
      model: 'deepseek-chat',
      temperature: 0.2,
      max_tokens: 2048,
      is_active: true,
    }),
  })
  await apiJson('/api/v1/providers', {
    method: 'POST',
    body: JSON.stringify({
      name: 'Claude 3.5 Sonnet 备用',
      provider_type: 'anthropic_compat',
      base_url: 'https://api.anthropic.com',
      api_key: 'sk-ant-demo-4444555566667777',
      model: 'claude-3-5-sonnet-latest',
      temperature: 0.2,
      max_tokens: 2048,
      is_active: false,
    }),
  })

  // 4. Synthetic Notification Channels (Feishu + DingTalk + SMTP)
  const feishu = await apiJson('/api/v1/channels', {
    method: 'POST',
    body: JSON.stringify({
      name: '飞书情报群机器人',
      channel_type: 'webhook',
      webhook_format: 'feishu',
      config_json: {
        url: 'https://open.feishu.cn/open-apis/bot/v2/hook/demo-feishu-hook-token-01',
      },
      enabled: true,
    }),
  })
  await apiJson('/api/v1/channels', {
    method: 'POST',
    body: JSON.stringify({
      name: '钉钉研究小组机器人',
      channel_type: 'webhook',
      webhook_format: 'dingtalk',
      config_json: {
        url: 'https://oapi.dingtalk.com/robot/send?access_token=demo_dingtalk_tok_02',
        secret: 'SEC_demo_dingtalk_secret_8899',
      },
      enabled: true,
    }),
  })
  await apiJson('/api/v1/channels', {
    method: 'POST',
    body: JSON.stringify({
      name: '每日简报邮箱 (QQ SMTP)',
      channel_type: 'email_smtp',
      config_json: {
        host: 'smtp.qq.com',
        port: 587,
        username: 'radar@example.com',
        password: 'demo-smtp-auth-code',
        from_addr: 'radar@example.com',
        to_addrs: ['reader@example.com'],
        use_tls: true,
      },
      enabled: true,
    }),
  })

  // 5. Create 2 Chinese Topics & run crawls twice for dedup + heat_delta
  const topic1 = await apiJson('/api/v1/topics', {
    method: 'POST',
    body: JSON.stringify({
      name: '手冲咖啡与器具趋势',
      platform: 'xiaohongshu',
      keywords: ['手冲咖啡', '磨豆机'],
      connector_mode: 'fixture',
      schedule_interval_minutes: 360,
      max_notes_per_run: 5,
      report_schedule_cron: '0 9 * * *',
      custom_prompt: '重点关注 500 元以内高性价比入门手冲器具与真实使用痛点，过滤纯探店打卡。',
      enabled: true,
    }),
  })
  const topic2 = await apiJson('/api/v1/topics', {
    method: 'POST',
    body: JSON.stringify({
      name: 'AI Agent 工作流实战',
      platform: 'xiaohongshu',
      keywords: ['AI Agent', '自动化效率'],
      connector_mode: 'fixture',
      schedule_cron: '0 */6 * * *',
      max_notes_per_run: 4,
      report_schedule_cron: '0 20 * * *',
      enabled: true,
    }),
  })

  await apiJson('/api/v1/topics/' + topic1.id + '/run', { method: 'POST' })
  await apiJson('/api/v1/topics/' + topic1.id + '/run', { method: 'POST' })
  await apiJson('/api/v1/topics/' + topic2.id + '/run', { method: 'POST' })
  await apiJson('/api/v1/topics/' + topic2.id + '/run', { method: 'POST' })

  // 5b. Seed decoupled schedule jobs
  await apiJson('/api/v1/schedules', {
    method: 'POST',
    body: JSON.stringify({
      name: '手冲咖啡每日早报采集',
      job_type: 'crawl',
      topic_id: topic1.id,
      trigger_type: 'cron',
      cron_expr: '0 8 * * *',
      timezone: 'Asia/Shanghai',
      max_notes_per_run: 5,
      enabled: true,
    }),
  })
  await apiJson('/api/v1/schedules', {
    method: 'POST',
    body: JSON.stringify({
      name: '手冲咖啡趋势早报推送',
      job_type: 'report',
      topic_id: topic1.id,
      trigger_type: 'cron',
      cron_expr: '0 9 * * *',
      timezone: 'Asia/Shanghai',
      report_days: 7,
      enabled: true,
    }),
  })
  await apiJson('/api/v1/schedules', {
    method: 'POST',
    body: JSON.stringify({
      name: 'AI Agent 早晚双次采集',
      job_type: 'crawl',
      topic_id: topic2.id,
      trigger_type: 'cron',
      cron_expr: '0 9,21 * * *',
      timezone: 'Asia/Shanghai',
      max_notes_per_run: 5,
      enabled: true,
    }),
  })

  // 5c. Save a second prompt version so version history displays cleanly
  const currentPrompt = await apiJson('/api/v1/settings/prompts')
  await apiJson('/api/v1/settings/prompts', {
    method: 'PUT',
    body: JSON.stringify({
      system_prompt: currentPrompt.system_prompt,
      user_prompt_template: currentPrompt.user_prompt_template,
      name: '高性价比消费避坑版',
      change_note: '优先筛选真实测评与价格对比',
    }),
  })

  // 6. Generate periodic report with dry-run dispatch
  await apiJson('/api/v1/reports/generate', {
    method: 'POST',
    body: JSON.stringify({
      topic_id: topic1.id,
      days: 7,
      include_already_reported: false,
      channel_ids: [feishu.id],
      dry_run: true,
      allow_extractive_fallback: true,
    }),
  })
  await apiJson('/api/v1/reports/generate', {
    method: 'POST',
    body: JSON.stringify({
      topic_id: topic2.id,
      days: 7,
      include_already_reported: false,
      channel_ids: [feishu.id],
      dry_run: true,
      allow_extractive_fallback: true,
    }),
  })
}

async function capture() {
  await seedDemoData()
  const browser = await chromium.launch({ headless: true })
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()

  const snap = async (filename, url, waitForHeading, afterAction) => {
    await page.goto(`${APP_URL}${url}`, { waitUntil: 'networkidle' })
    if (waitForHeading) {
      await page.getByRole('heading', { name: waitForHeading }).waitFor({ timeout: 10000 })
    }
    if (afterAction) {
      await afterAction()
    }
    await page.waitForTimeout(350)
    await page.screenshot({ path: resolve(OUT_DIR, filename), fullPage: false })
    console.log(`[captured] ${filename}`)
  }

  try {
    await snap('01-overview.png', '/', '系统总览')
    await snap('02-settings-auth.png', '/settings?tab=credentials', '小红书鉴权与会话凭据')
    await snap('03-settings-llm.png', '/settings?tab=llm', 'LLM 模型服务商管理')
    await snap('04-settings-prompts.png', '/settings?tab=prompts', 'LLM 报告提示词配置')
    await snap('05-settings-channels.png', '/settings?tab=channels', '报告推送通知渠道')
    await snap('06-topics-schedules.png', '/topics', '主题管理')
    await snap('06b-schedules-cron.png', '/schedules', '任务调度')
    await snap('07-notes-drawer.png', '/notes', '笔记浏览器', async () => {
      await page.getByRole('button', { name: '详情' }).first().click()
      await page.getByText(/互动与热度历史快照/).waitFor({ timeout: 8000 })
    })
    await snap('08-heat-trends.png', '/trends', '热度趋势分析')
    await snap('09-periodic-report.png', '/reports', '周期报告')
  } finally {
    await context.close()
    await browser.close()
  }
}

capture().catch((err) => {
  console.error('[capture_manual_screenshots] FAILED:', err)
  process.exit(1)
})
