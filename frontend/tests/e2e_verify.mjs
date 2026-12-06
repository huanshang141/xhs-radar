import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const APP_URL = (process.env.APP_URL || process.env.BASE_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '')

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
  return { status: res.status, ok: res.ok, data }
}

async function seedFixtureData() {
  const health = await apiJson('/healthz')
  assert.equal(health.status, 200, `Expected /healthz 200, got ${health.status}`)
  assert.equal(health.data?.status, 'ok', 'Expected health status ok')

  // Ensure default locale is zh-CN before UI verification
  await apiJson('/api/v1/settings/app', {
    method: 'PATCH',
    body: JSON.stringify({ locale: 'zh-CN' }),
  })

  const stamp = Date.now()
  const topicName = `Playwright 演示主题 ${stamp}`
  const createTopic = await apiJson('/api/v1/topics', {
    method: 'POST',
    body: JSON.stringify({
      name: topicName,
      platform: 'xiaohongshu',
      keywords: [`手冲咖啡_${stamp}`],
      connector_mode: 'fixture',
      max_notes_per_run: 3,
      enabled: true,
    }),
  })
  assert.equal(createTopic.status, 201, `Topic creation failed: ${JSON.stringify(createTopic.data)}`)
  const topicId = createTopic.data.id

  // Run twice to exercise deduplication & snapshot time-series
  const run1 = await apiJson(`/api/v1/topics/${topicId}/run`, { method: 'POST' })
  assert.equal(run1.status, 200, `First run failed: ${JSON.stringify(run1.data)}`)
  assert.ok(run1.data.new_notes >= 1, 'Expected new notes on first run')

  const run2 = await apiJson(`/api/v1/topics/${topicId}/run`, { method: 'POST' })
  assert.equal(run2.status, 200, `Second run failed: ${JSON.stringify(run2.data)}`)
  assert.equal(run2.data.new_notes, 0, 'Expected 0 new notes on second run (dedup)')
  assert.ok(run2.data.updated_notes >= 1, 'Expected updated notes on second run')

  // Generate report (with extractive fallback if no live LLM provider is active)
  const genReport = await apiJson('/api/v1/reports/generate', {
    method: 'POST',
    body: JSON.stringify({
      topic_id: topicId,
      days: 7,
      include_already_reported: false,
      dry_run: true,
      allow_extractive_fallback: true,
    }),
  })
  assert.equal(genReport.status, 201, `Report generation failed: ${JSON.stringify(genReport.data)}`)
  assert.ok(genReport.data.note_count >= 1, 'Expected generated report to include notes')

  // Ensure at least one enabled channel exists so Reports Dispatch dry-run works cleanly
  let createdChannelId = null
  const existingChannels = await apiJson('/api/v1/channels')
  const hasEnabledChannel = Array.isArray(existingChannels.data) && existingChannels.data.some((c) => c.enabled)
  if (!hasEnabledChannel) {
    const chRes = await apiJson('/api/v1/channels', {
      method: 'POST',
      body: JSON.stringify({
        name: `Playwright 演练 Webhook ${stamp}`,
        channel_type: 'webhook',
        webhook_format: 'generic',
        config_json: { url: 'https://example.com/playwright-dry-run-hook' },
        enabled: true,
      }),
    })
    assert.equal(chRes.status, 201, `Channel creation failed: ${JSON.stringify(chRes.data)}`)
    createdChannelId = chRes.data.id
  }

  return { topicId, topicName, reportId: genReport.data.id, createdChannelId }
}

async function checkHorizontalOverflow(page, label) {
  const dims = await page.evaluate(() => {
    const vw = window.innerWidth
    const clipped = []
    for (const el of document.querySelectorAll('*')) {
      const style = getComputedStyle(el)
      if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') continue
      const rect = el.getBoundingClientRect()
      if (rect.width === 0 || rect.height === 0) continue
      let p = el.parentElement
      let insideScrollX = false
      while (p && p !== document.documentElement) {
        const ps = getComputedStyle(p)
        if (ps.overflowX === 'auto' || ps.overflowX === 'scroll') {
          insideScrollX = true
          break
        }
        p = p.parentElement
      }
      if (!insideScrollX && rect.right > vw + 2) {
        clipped.push({
          tag: el.tagName.toLowerCase(),
          text: (el.innerText || '').trim().slice(0, 40),
          right: Math.round(rect.right),
        })
      }
    }
    return {
      scrollWidth: document.documentElement.scrollWidth,
      innerWidth: vw,
      clippedCount: clipped.length,
      clippedSample: clipped.slice(0, 5),
    }
  })
  assert.ok(
    dims.scrollWidth <= dims.innerWidth + 2,
    `[${label}] Horizontal overflow detected: scrollWidth=${dims.scrollWidth}, innerWidth=${dims.innerWidth}`,
  )
  assert.equal(
    dims.clippedCount,
    0,
    `[${label}] Element(s) extend past viewport width (${dims.innerWidth}): ${JSON.stringify(dims.clippedSample)}`,
  )
}

async function verifyViewport(browser, viewport, { runInteractions }) {
  const context = await browser.newContext({ viewport })
  const page = await context.newPage()

  const consoleErrors = []
  const pageErrors = []
  const serverErrors = []
  const apiErrors = []

  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text())
    }
  })
  page.on('pageerror', (err) => {
    pageErrors.push(String(err))
  })
  page.on('response', (res) => {
    if (res.status() >= 500) {
      serverErrors.push(`${res.status()} ${res.url()}`)
    }
    if (res.url().includes('/api/') && res.status() >= 400) {
      apiErrors.push(`${res.status()} ${res.url()}`)
    }
  })

  // Default Simplified Chinese routes (7 routes)
  const routes = [
    { path: '/', heading: '系统总览' },
    { path: '/topics', heading: '主题管理' },
    { path: '/schedules', heading: '任务调度' },
    { path: '/notes', heading: '笔记浏览器' },
    { path: '/trends', heading: '热度趋势分析' },
    { path: '/reports', heading: '周期报告' },
    { path: '/settings', heading: '设置与扩展' },
  ]

  for (const route of routes) {
    await page.goto(`${APP_URL}${route.path}`, { waitUntil: 'networkidle' })
    await page.getByRole('heading', { name: route.heading }).waitFor({ timeout: 10000 })
    const bodyText = await page.evaluate(() => document.body.innerText.trim())
    assert.ok(bodyText.length > 50, `Expected meaningful content on ${route.path}`)
    await checkHorizontalOverflow(page, `${viewport.width}x${viewport.height} ${route.path}`)
  }

  // Verify all 5 Settings tabs render cleanly in Simplified Chinese
  await page.goto(`${APP_URL}/settings`, { waitUntil: 'networkidle' })
  const settingsTabs = [
    { label: '平台鉴权', marker: '小红书鉴权与会话凭据' },
    { label: 'LLM 模型', marker: 'LLM 模型服务商管理' },
    { label: '提示词配置', marker: 'LLM 报告提示词配置' },
    { label: '通知渠道', marker: '报告推送通知渠道' },
    { label: '扩展与记忆', marker: '平台连接器、适配器与 Hy-Memory 记忆架构' },
  ]
  for (const tab of settingsTabs) {
    await page.getByRole('button', { name: tab.label, exact: true }).click()
    await page.getByRole('heading', { name: tab.marker }).waitFor({ timeout: 8000 })
    await checkHorizontalOverflow(page, `${viewport.width}x${viewport.height} /settings#${tab.label}`)
  }

  if (runInteractions) {
    // 1. Open and close New Topic modal on /topics (decoupled from scheduling)
    await page.goto(`${APP_URL}/topics`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: '新建主题' }).click()
    await page.getByRole('heading', { name: '创建监控主题' }).waitFor({ timeout: 5000 })
    await page.getByRole('button', { name: '取消' }).click()

    // 1b. Create a decoupled schedule job with visual CronBuilder & preview on /schedules
    await page.goto(`${APP_URL}/schedules`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: '新建调度任务' }).click()
    await page.getByRole('heading', { name: '新建调度任务' }).waitFor({ timeout: 5000 })
    await page.getByPlaceholder('例如：手冲咖啡每日早报').fill('Playwright 每日早报调度')
    await page.getByRole('button', { name: '每天 09:00', exact: true }).click()
    await page.getByText(/执行规则解读[:：]\s*每天 09:00/).waitFor({ timeout: 8000 })
    await page.getByRole('button', { name: '保存' }).click()
    await page.getByRole('heading', { name: 'Playwright 每日早报调度' }).waitFor({ timeout: 8000 })

    // 2. Open NoteDetailDrawer on /notes and inspect snapshot history
    await page.goto(`${APP_URL}/notes`, { waitUntil: 'networkidle' })
    const detailsBtn = page.getByRole('button', { name: '详情' }).first()
    await detailsBtn.waitFor({ timeout: 8000 })
    await detailsBtn.click()
    await page.getByText(/互动与热度历史快照/).waitFor({ timeout: 8000 })
    await page.keyboard.press('Escape').catch(() => {})
    const closeDrawerBtn = page.getByRole('button', { name: '关闭抽屉' }).first()
    if (await closeDrawerBtn.isVisible().catch(() => false)) {
      await closeDrawerBtn.click()
    }

    // 3. Trends bucket & days controls on /trends (custom Select combobox)
    await page.goto(`${APP_URL}/trends`, { waitUntil: 'networkidle' })
    await page.getByRole('combobox', { name: '选择时间范围' }).click()
    await page.getByRole('option', { name: '最近 7 天' }).click()
    await page.getByRole('button', { name: '按小时', exact: true }).click()
    await page.waitForLoadState('networkidle')
    await page.getByRole('button', { name: '按天', exact: true }).click()
    await page.getByRole('combobox', { name: '选择时间范围' }).click()
    await page.getByRole('option', { name: '最近 14 天' }).click()
    await page.waitForLoadState('networkidle')

    // 4. Reports Markdown view toggle, Dispatch modal & Async Report Generation Task Progress on /reports
    await page.goto(`${APP_URL}/reports`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: 'Markdown 源码' }).click()
    await page.getByRole('button', { name: '结构化视图' }).waitFor({ timeout: 5000 })
    await page.getByRole('button', { name: '结构化视图' }).click()
    await page.getByRole('button', { name: '立即推送' }).click()
    await page.getByRole('heading', { name: '推送报告' }).waitFor({ timeout: 5000 })
    await page.getByRole('button', { name: '执行演练推送' }).click()
    await page.getByRole('heading', { name: '推送报告' }).waitFor({ state: 'hidden', timeout: 8000 })

    // 4b. Async report generation: modal closes immediately, switches to Task Progress tab, and completes
    await page.getByRole('button', { name: '生成报告' }).first().click()
    await page.getByRole('heading', { name: '生成周期情报报告' }).waitFor({ timeout: 5000 })
    await page.getByLabel('包含之前已生成过报告的笔记').check()
    await page.locator('form').getByRole('button', { name: '生成报告' }).click()
    await page.getByRole('heading', { name: '生成周期情报报告' }).waitFor({ state: 'hidden', timeout: 5000 })
    await page.getByRole('button', { name: '查看报告' }).first().waitFor({ timeout: 15000 })
    await page.getByRole('button', { name: '查看报告' }).first().click()
    await page.getByRole('button', { name: '立即推送' }).waitFor({ timeout: 8000 })

    // 5. Prompt Configuration: preview, save new version, rollback via version history, and reset
    await page.goto(`${APP_URL}/settings?tab=prompts`, { waitUntil: 'networkidle' })
    await page.getByRole('heading', { name: 'LLM 报告提示词配置' }).waitFor({ timeout: 8000 })
    await page.getByRole('button', { name: '实时预览 Prompt' }).click()
    await page.getByRole('heading', { name: 'Prompt 渲染预览' }).waitFor({ timeout: 8000 })
    await page.getByRole('button', { name: '关闭弹窗' }).click()
    await page.getByPlaceholder('例如：侧重高性价比避坑版').fill('E2E 历史版本')
    await page.getByRole('button', { name: '保存为新版本' }).click()
    await page.getByText('提示词配置已保存').waitFor({ timeout: 8000 })
    await page.getByText('E2E 历史版本').first().waitFor({ timeout: 8000 })
    await page.getByRole('button', { name: '恢复默认提示词' }).click()
    await page.getByText('已恢复默认简体中文提示词').waitFor({ timeout: 8000 })

    // 5b. Verify QR Login button is present on Credentials tab
    await page.goto(`${APP_URL}/settings?tab=credentials`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: /扫码登录小红书/ }).waitFor({ timeout: 5000 })

    // 6. Run Assistant query on Settings -> Assistant & Hy-Memory tab
    await page.goto(`${APP_URL}/settings?tab=extensions`, { waitUntil: 'networkidle' })
    const queryInput = page.getByPlaceholder(/搜索关于手冲咖啡/)
    await queryInput.waitFor({ timeout: 8000 })
    await queryInput.fill('summarize trends')
    await page.getByRole('button', { name: '发送测试' }).click()
    await page.getByText('助手回复').waitFor({ timeout: 10000 })

    // 7. Language switcher: 中文 -> EN -> 中文
    await page.goto(`${APP_URL}/`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: 'EN', exact: true }).first().click()
    await page.getByRole('heading', { name: 'Overview' }).waitFor({ timeout: 8000 })
    await page.getByRole('button', { name: '中文', exact: true }).first().click()
    await page.getByRole('heading', { name: '系统总览' }).waitFor({ timeout: 8000 })
  } else {
    // Exercise mobile slide-over drawer navigation on 375px viewport
    await page.goto(`${APP_URL}/`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: '打开导航菜单' }).click()
    const mobileNavLink = page.getByRole('navigation', { name: '主导航栏' }).getByRole('link', { name: '热度趋势' })
    await mobileNavLink.waitFor({ timeout: 5000 })
    await mobileNavLink.click()
    await page.getByRole('heading', { name: '热度趋势分析' }).waitFor({ timeout: 8000 })
    await checkHorizontalOverflow(page, `${viewport.width}x${viewport.height} mobile-drawer->/trends`)

    // Open and close NoteDetailDrawer on mobile /notes
    await page.goto(`${APP_URL}/notes`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: '查看历史快照' }).first().click()
    await page.getByText(/互动与热度历史快照/).waitFor({ timeout: 8000 })
    await checkHorizontalOverflow(page, `${viewport.width}x${viewport.height} mobile-note-drawer`)
    await page.getByRole('button', { name: '关闭抽屉' }).first().click()

    // Open and close Schedule modal on mobile /schedules
    await page.goto(`${APP_URL}/schedules`, { waitUntil: 'networkidle' })
    await page.getByRole('button', { name: '新建调度任务' }).click()
    await page.getByRole('heading', { name: '新建调度任务' }).waitFor({ timeout: 5000 })
    await checkHorizontalOverflow(page, `${viewport.width}x${viewport.height} mobile-schedule-modal`)
    await page.getByRole('button', { name: '取消' }).click()
  }

  await context.close()

  assert.deepEqual(consoleErrors, [], `Console errors in ${viewport.width}x${viewport.height}: ${consoleErrors.join('; ')}`)
  assert.deepEqual(pageErrors, [], `Page errors in ${viewport.width}x${viewport.height}: ${pageErrors.join('; ')}`)
  assert.deepEqual(serverErrors, [], `5xx responses in ${viewport.width}x${viewport.height}: ${serverErrors.join('; ')}`)
  assert.deepEqual(apiErrors, [], `Unexpected >=400 API responses in ${viewport.width}x${viewport.height}: ${apiErrors.join('; ')}`)
}

async function main() {
  console.log(`[e2e_verify] Target APP_URL: ${APP_URL}`)
  const seeded = await seedFixtureData()
  console.log(`[e2e_verify] Seeded fixture topic #${seeded.topicId} and report #${seeded.reportId}`)

  const browser = await chromium.launch({ headless: true })
  try {
    await verifyViewport(browser, { width: 1440, height: 900 }, { runInteractions: true })
    console.log('[e2e_verify] Desktop 1440x900 verification passed')
    await verifyViewport(browser, { width: 375, height: 812 }, { runInteractions: false })
    console.log('[e2e_verify] Mobile 375x812 verification passed')
  } finally {
    await browser.close()
    if (seeded.createdChannelId) {
      await apiJson(`/api/v1/channels/${seeded.createdChannelId}`, { method: 'DELETE' }).catch(() => {})
    }
  }

  console.log('[e2e_verify] ALL PLAYWRIGHT E2E CHECKS PASSED')
}

main().catch((err) => {
  console.error('[e2e_verify] FAILED:', err)
  process.exit(1)
})
