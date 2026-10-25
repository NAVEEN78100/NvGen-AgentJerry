const TOKEN_KEY = 'agentjerry.token'

export function getToken(): string | null {
  try { return localStorage.getItem(TOKEN_KEY) } catch { return null }
}
export function setToken(t: string | null) {
  try { t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY) } catch { /* storage unavailable */ }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) { super(message); this.status = status }
}

type Opts = { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal }

let renewing: Promise<boolean> | null = null

/** Swap the httpOnly sign-in cookie for a fresh access token. Concurrent callers share one request. */
export function renew(): Promise<boolean> {
  renewing ??= fetch('/api/auth/refresh', { method: 'POST' })
    .then(async r => { const tok = r.ok ? (await r.json()).token : null; if (tok) setToken(tok); return !!tok })
    .catch(() => false)
    .finally(() => { setTimeout(() => { renewing = null }, 0) })
  return renewing
}

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const headers: Record<string, string> = {}
  const t = getToken()
  if (t) headers.Authorization = `Bearer ${t}`
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(opts.body) }
  const send = () => fetch(`/api${path}`, { method: opts.method || (body ? 'POST' : 'GET'), headers, body, signal: opts.signal })
  let res: Response
  try {
    res = await send()
    // access tokens are short-lived: renew once from the sign-in cookie, then retry
    if (res.status === 401 && !path.startsWith('/auth/') && t && await renew()) {
      headers.Authorization = `Bearer ${getToken()}`
      res = await send()
    }
  } catch (e: any) {
    if (e?.name === 'AbortError') throw e
    throw new ApiError(0, 'Can’t reach the NvGen-AgentJerry server. Check that it’s running.')
  }
  if (res.status === 401 && !path.startsWith('/auth/login') && !path.startsWith('/auth/refresh')) {
    setToken(null)
    window.dispatchEvent(new Event('agentjerry:logout'))
  }
  const text = await res.text()
  const data = text ? (() => { try { return JSON.parse(text) } catch { return text } })() : null
  if (!res.ok) {
    let msg = 'Something went wrong.'
    if (data && typeof data === 'object' && 'detail' in data) {
      const d = (data as any).detail
      msg = typeof d === 'string' ? d : Array.isArray(d) ? d.map((x: any) => x.msg).join('; ') : msg
    }
    throw new ApiError(res.status, msg)
  }
  return data as T
}

/** Download a file from an authenticated endpoint (renews the session once if needed). */
export async function download(path: string, fallbackName: string): Promise<void> {
  const get = () => fetch(`/api${path}`, { headers: { Authorization: `Bearer ${getToken() || ''}` } })
  let res = await get()
  if (res.status === 401 && await renew()) res = await get()
  if (!res.ok) {
    let msg = 'Couldn’t download the file.'
    try { msg = (await res.json()).detail || msg } catch { /* not JSON */ }
    throw new ApiError(res.status, msg)
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') || '')?.[1] || fallbackName
  const url = URL.createObjectURL(await res.blob())
  const a = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
