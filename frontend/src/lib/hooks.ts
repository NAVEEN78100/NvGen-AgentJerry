import { useCallback, useEffect, useRef, useState } from 'react'
import { api, getToken, renew } from './api'

/** Fetch JSON with loading/error state; `reload()` refetches; optional polling. */
export function useApi<T>(path: string | null, opts: { poll?: number | ((d: T | undefined) => number | false) } = {}) {
  const [data, setData] = useState<T | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState<boolean>(!!path)
  const dataRef = useRef<T | undefined>(undefined)
  const pollRef = useRef(opts.poll)
  pollRef.current = opts.poll

  const load = useCallback(async (signal?: AbortSignal) => {
    if (!path) return
    try {
      const d = await api<T>(path, { signal })
      dataRef.current = d
      setData(d)
      setError(null)
    } catch (e: any) {
      if (e?.name !== 'AbortError') setError(e.message)
    } finally {
      setLoading(false)
    }
  }, [path])

  useEffect(() => {
    if (!path) return
    const ctrl = new AbortController()
    let timer: number | undefined
    let alive = true
    const tick = async () => {
      await load(ctrl.signal)
      if (!alive) return
      const p = pollRef.current
      const ms = typeof p === 'function' ? p(dataRef.current) : p
      if (ms) timer = window.setTimeout(tick, ms)
    }
    setLoading(true)
    tick()
    return () => { alive = false; ctrl.abort(); if (timer) clearTimeout(timer) }
  }, [path, load])

  return { data, setData, error, loading, reload: () => load() }
}

export function useKey(handler: (e: KeyboardEvent) => void, deps: unknown[]) {
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return
      handler(e)
    }
    window.addEventListener('keydown', h)
    return () => window.removeEventListener('keydown', h)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
}

/** Follow a server-sent-events endpoint (with the session's auth header) and call
 *  `onEvent` for each `data:` message. Returns whether the stream is connected. */
export function useEventStream<T>(path: string | null, onEvent: (d: T) => void): boolean {
  const [live, setLive] = useState(false)
  const cb = useRef(onEvent)
  cb.current = onEvent
  useEffect(() => {
    if (!path) return
    const ctrl = new AbortController()
    ;(async () => {
      try {
        const open = () => fetch(`/api${path}`, { headers: { Authorization: `Bearer ${getToken() || ''}`, Accept: 'text/event-stream' }, signal: ctrl.signal })
        let res = await open()
        if (res.status === 401 && await renew()) res = await open()
        if (!res.ok || !res.body) return
        setLive(true)
        const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
        let buf = ''
        for (;;) {
          const { value, done } = await reader.read()
          if (done) break
          buf += value
          let i
          while ((i = buf.indexOf('\n\n')) >= 0) {
            const chunk = buf.slice(0, i); buf = buf.slice(i + 2)
            const data = chunk.split('\n').filter(l => l.startsWith('data: ')).map(l => l.slice(6)).join('\n')
            if (data) { try { cb.current(JSON.parse(data)) } catch { /* ignore a malformed event */ } }
          }
        }
      } catch { /* aborted or dropped: callers keep polling as a fallback */ } finally { setLive(false) }
    })()
    return () => ctrl.abort()
  }, [path])
  return live
}
