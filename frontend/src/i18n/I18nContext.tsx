import React, { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api } from '../api/client'
import type { AppLocale } from '../types/api'
import { enUS } from './en-US'
import { zhCN, type TranslationKey } from './zh-CN'

const STORAGE_KEY = 'xhs_radar_locale'
const DICTS: Record<AppLocale, Record<TranslationKey, string>> = {
  'zh-CN': zhCN,
  'en-US': enUS,
}

interface I18nContextValue {
  locale: AppLocale
  setLocale: (next: AppLocale) => Promise<void>
  t: (key: TranslationKey, vars?: Record<string, string | number>) => string
}

const I18nContext = createContext<I18nContextValue | null>(null)

function readInitialLocale(): AppLocale {
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY)
    if (saved === 'zh-CN' || saved === 'en-US') {
      return saved
    }
  } catch {
    // ignore storage access errors
  }
  return 'zh-CN'
}

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const [locale, setLocaleState] = useState<AppLocale>(readInitialLocale)

  useEffect(() => {
    document.documentElement.lang = locale
    document.title = DICTS[locale]['app.title']
  }, [locale])

  useEffect(() => {
    let active = true
    api
      .getAppSettings()
      .then((res) => {
        if (!active) return
        if (res.locale === 'zh-CN' || res.locale === 'en-US') {
          setLocaleState(res.locale)
          try {
            window.localStorage.setItem(STORAGE_KEY, res.locale)
          } catch {
            // ignore
          }
        }
      })
      .catch(() => {
        // fallback to localStorage / zh-CN default
      })
    return () => {
      active = false
    }
  }, [])

  const setLocale = useCallback(async (next: AppLocale) => {
    setLocaleState(next)
    try {
      window.localStorage.setItem(STORAGE_KEY, next)
    } catch {
      // ignore
    }
    try {
      await api.updateAppSettings(next)
    } catch {
      // keep UI switched even if offline
    }
  }, [])

  const t = useCallback(
    (key: TranslationKey, vars?: Record<string, string | number>): string => {
      let text: string = DICTS[locale][key] ?? DICTS['zh-CN'][key] ?? key
      if (vars) {
        for (const [k, v] of Object.entries(vars)) {
          text = text.split(`{{${k}}}`).join(String(v))
        }
      }
      return text
    },
    [locale],
  )

  return (
    <I18nContext.Provider value={{ locale, setLocale, t }}>
      {children}
    </I18nContext.Provider>
  )
}

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext)
  if (!ctx) {
    throw new Error('useI18n must be used within I18nProvider')
  }
  return ctx
}
