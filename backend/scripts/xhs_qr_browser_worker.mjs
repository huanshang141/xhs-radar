import path from 'node:path'
import { fileURLToPath, pathToFileURL } from 'node:url'
import { createRequire } from 'node:module'

const __filename = fileURLToPath(import.meta.url)
const __dirname = path.dirname(__filename)

const DEFAULT_UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
const MAX_LIFETIME_MS = 195_000

function emit(obj) {
  process.stdout.write(`${JSON.stringify(obj)}\n`)
}

async function loadPlaywright() {
  const candidates = [
    path.resolve(__dirname, '../../frontend/node_modules/playwright/index.mjs'),
  ]
  for (const cand of candidates) {
    try {
      const mod = await import(pathToFileURL(cand).href)
      if (mod?.chromium) return mod
    } catch {
      // Try next fallback
    }
  }
  const require = createRequire(import.meta.url)
  return require('playwright')
}

async function main() {
  let playwright
  try {
    playwright = await loadPlaywright()
  } catch (err) {
    emit({
      event: 'error',
      message: `无法加载 Playwright 模块：${err?.message || String(err)}`,
    })
    process.exit(1)
  }

  const { chromium } = playwright
  let browser = null
  let shuttingDown = false
  let confirmedEmitted = false
  let finalizing = false
  let pollInterval = null
  let lifeTimer = null

  const shutdown = async (code = 0) => {
    if (shuttingDown) return
    shuttingDown = true
    if (pollInterval) clearInterval(pollInterval)
    if (lifeTimer) clearTimeout(lifeTimer)
    if (browser) {
      try {
        await browser.close()
      } catch {
        // Ignore close errors
      }
      browser = null
    }
    process.exit(code)
  }

  process.on('SIGTERM', () => void shutdown(0))
  process.on('SIGINT', () => void shutdown(0))
  process.stdin.resume()
  process.stdin.on('end', () => void shutdown(0))
  process.stdin.on('close', () => void shutdown(0))

  try {
    browser = await chromium.launch({
      headless: true,
      args: ['--disable-blink-features=AutomationControlled', '--no-sandbox'],
    })

    const context = await browser.newContext({
      userAgent: DEFAULT_UA,
      locale: 'zh-CN',
      viewport: { width: 1280, height: 800 },
    })
    await context.addInitScript(() => {
      Object.defineProperty(navigator, 'webdriver', { get: () => undefined })
    })

    const page = await context.newPage()

    let guestWebSession = null
    let latestNickname = null
    let latestUserId = null
    let qrCodeConfirmedAt = null

    const extractDedupCookies = (cookies) => {
      const map = new Map()
      for (const c of cookies) {
        if (!c?.name || c.value === undefined || c.value === null) continue
        const existing = map.get(c.name)
        // Prefer .xiaohongshu.com domain cookies over narrower hosts when duplicated
        if (!existing || (c.domain && c.domain.includes('.xiaohongshu.com'))) {
          map.set(c.name, String(c.value))
        }
      }
      return map
    }

    const checkAndFinalizeLogin = async (source) => {
      if (shuttingDown || confirmedEmitted || finalizing) return
      finalizing = true
      try {
        let cookies = await context.cookies('https://www.xiaohongshu.com')
        let cookieMap = extractDedupCookies(cookies)
        let ws = cookieMap.get('web_session') || ''
        let a1 = cookieMap.get('a1') || ''

        const sessionChanged = Boolean(ws && guestWebSession && ws !== guestWebSession)
        const isLoggedInPrefix = Boolean(ws && !ws.startsWith('0300'))
        const hasConfirmedSignal =
          sessionChanged ||
          Boolean(qrCodeConfirmedAt && isLoggedInPrefix) ||
          Boolean(latestNickname && ws)

        if (!a1 || !hasConfirmedSignal) {
          return
        }

        if (qrCodeConfirmedAt) {
          await page.waitForTimeout(600)
          cookies = await context.cookies('https://www.xiaohongshu.com')
          cookieMap = extractDedupCookies(cookies)
          ws = cookieMap.get('web_session') || ''
          a1 = cookieMap.get('a1') || ''
        }

        if (!latestNickname) {
          try {
            const selfInfo = await page.evaluate(async () => {
              const r = await fetch('https://edith.xiaohongshu.com/api/sns/web/v1/user/selfinfo', {
                credentials: 'include',
              })
              return await r.json()
            })
            const d = selfInfo?.data || {}
            if (selfInfo?.success && d && d.guest !== true) {
              latestNickname = d.nickname || d.basic_info?.nickname || null
              latestUserId = d.user_id || d.basic_info?.user_id || latestUserId
            }
          } catch {
            // Optional enrichment only; backend will also verify_auth
          }
        }

        const entries = Array.from(cookieMap.entries()).filter(([, v]) => v !== '')
        const cookieStr = entries.map(([k, v]) => `${k}=${v}`).join('; ')
        confirmedEmitted = true
        emit({
          event: 'confirmed',
          source,
          cookie_str: cookieStr,
          cookie_keys: entries.map(([k]) => k),
          nickname: latestNickname || null,
          user_id: latestUserId || null,
          user_agent: DEFAULT_UA,
        })
        await shutdown(0)
      } finally {
        finalizing = false
      }
    }

    page.on('response', async (res) => {
      if (shuttingDown || confirmedEmitted) return
      const url = res.url()
      const status = res.status()

      try {
        if (url.includes('/api/sns/web/v1/login/activate')) {
          const j = await res.json().catch(() => null)
          const sess = j?.data?.session
          if (sess && !guestWebSession) {
            guestWebSession = String(sess)
          }
        } else if (url.includes('/api/qrcode/userinfo')) {
          if (status === 461 || status === 471) {
            emit({
              event: 'status',
              status: 'error',
              message: '触发小红书安全验证，请刷新二维码或改用手动导入 cURL',
            })
            return
          }
          const j = await res.json().catch(() => null)
          const codeStatus = j?.data?.codeStatus ?? j?.data?.code_status
          if (codeStatus === 0) {
            emit({
              event: 'status',
              status: 'pending',
              code_status: 0,
              message: '等待小红书 App 扫码...',
            })
          } else if (codeStatus === 1) {
            emit({
              event: 'status',
              status: 'scanned',
              code_status: 1,
              message: '已扫码，请在手机端点击确认登录',
            })
          } else if (codeStatus === 2) {
            qrCodeConfirmedAt = qrCodeConfirmedAt || Date.now()
            emit({
              event: 'status',
              status: 'scanned',
              code_status: 2,
              message: '手机端已确认，正在同步小红书登录凭据...',
            })
            void checkAndFinalizeLogin('userinfo_code_2')
          } else if (codeStatus === 3) {
            emit({
              event: 'status',
              status: 'expired',
              code_status: 3,
              message: '二维码已过期，请点击刷新重新生成',
            })
          }
        } else if (url.includes('/api/sns/web/v1/login/qrcode/status')) {
          const j = await res.json().catch(() => null)
          emit({
            event: 'log',
            api: 'qrcode/status',
            http_status: status,
            success: j?.success ?? null,
            code: j?.code ?? null,
          })
          if (status === 461 || status === 471) {
            emit({
              event: 'status',
              status: 'error',
              message: '触发小红书安全验证，请刷新二维码或改用手动导入 cURL',
            })
            return
          }
          if (status === 200 && j?.success === true) {
            const uid = j?.data?.login_info?.user_id || j?.data?.user_id
            if (uid) latestUserId = String(uid)
            qrCodeConfirmedAt = qrCodeConfirmedAt || Date.now()
            setTimeout(() => void checkAndFinalizeLogin('qrcode_status_200'), 500)
          }
        } else if (
          url.includes('/api/sns/web/v2/user/me') ||
          url.includes('/api/sns/web/v1/user/selfinfo')
        ) {
          const j = await res.json().catch(() => null)
          const d = j?.data
          if (j?.success === true && d && d.guest !== true) {
            const nick = d.nickname || d.basic_info?.nickname
            const uid = d.user_id || d.basic_info?.user_id
            if (nick) latestNickname = String(nick)
            if (uid) latestUserId = String(uid)
            if (nick || uid) {
              void checkAndFinalizeLogin('user_me_authenticated')
            }
          }
        }
      } catch {
        // Ignore non-JSON or closed-page errors
      }
    })

    await page.goto('https://www.xiaohongshu.com/explore', {
      waitUntil: 'domcontentloaded',
      timeout: 25_000,
    })

    await page.waitForSelector('img.qrcode-img', { timeout: 20_000 })

    let qrSrc = ''
    for (let i = 0; i < 15; i += 1) {
      qrSrc = (await page.locator('img.qrcode-img').first().getAttribute('src')) || ''
      if (qrSrc.startsWith('data:image/')) break
      await page.waitForTimeout(200)
    }

    if (!qrSrc.startsWith('data:image/')) {
      emit({
        event: 'error',
        message: '未能从小红书页面获取有效的登录二维码图像',
      })
      await shutdown(1)
      return
    }

    const initCookies = await context.cookies('https://www.xiaohongshu.com')
    const initMap = extractDedupCookies(initCookies)
    if (!guestWebSession && initMap.get('web_session')) {
      guestWebSession = initMap.get('web_session')
    }

    emit({
      event: 'ready',
      qr_image_data_url: qrSrc,
      guest_web_session: guestWebSession,
    })

    pollInterval = setInterval(async () => {
      if (shuttingDown || confirmedEmitted) return
      await checkAndFinalizeLogin('timer')
      if (shuttingDown || confirmedEmitted) return
      try {
        const expiredVisible = await page
          .getByText('二维码已过期')
          .first()
          .isVisible()
          .catch(() => false)
        if (expiredVisible) {
          emit({
            event: 'status',
            status: 'expired',
            code_status: 3,
            message: '二维码已过期，请点击刷新重新生成',
          })
        }
      } catch {
        // Ignore DOM check errors during navigation
      }
    }, 1000)

    lifeTimer = setTimeout(() => {
      if (!confirmedEmitted) {
        emit({
          event: 'status',
          status: 'expired',
          code_status: 3,
          message: '二维码已过期，请点击刷新重新生成',
        })
      }
      void shutdown(0)
    }, MAX_LIFETIME_MS)
  } catch (err) {
    emit({
      event: 'error',
      message: `浏览器扫码会话异常：${err?.message || String(err)}`,
    })
    await shutdown(1)
  }
}

void main()
