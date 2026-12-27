/** Light / dark theme. "system" follows the device setting and changes with it. */
export type Theme = 'system' | 'light' | 'dark'
export const THEMES: Theme[] = ['system', 'light', 'dark']
const KEY = 'agentjerry.theme'

export function getTheme(): Theme {
  try {
    const t = localStorage.getItem(KEY)
    return t === 'light' || t === 'dark' ? t : 'system'
  } catch { return 'system' }
}

function systemDark(): boolean {
  return !!window.matchMedia?.('(prefers-color-scheme: dark)').matches
}

export function applyTheme(t: Theme = getTheme()) {
  const dark = t === 'dark' || (t === 'system' && systemDark())
  document.documentElement.classList.toggle('dark', dark)
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', dark ? '#0F1117' : '#F3F4F7')
}

export function setTheme(t: Theme) {
  try { localStorage.setItem(KEY, t) } catch { /* storage unavailable: still applies for this visit */ }
  applyTheme(t)
}

/** Call once at start-up, before the first render, so there's no flash of the wrong theme. */
export function initTheme() {
  applyTheme()
  window.matchMedia?.('(prefers-color-scheme: dark)').addEventListener?.('change', () => {
    if (getTheme() === 'system') applyTheme('system')
  })
}
