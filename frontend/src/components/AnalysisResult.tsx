import clsx from 'clsx'
import { Download, FileSpreadsheet, RotateCcw, Save, Search, Sparkles } from 'lucide-react'
import { useId, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { toast } from 'sonner'
import { api, download } from '../lib/api'
import type { Recommendations, ResultTable } from '../lib/types'
import { EmptyState, Spinner, Tabs } from './ui'

const NUMERIC = /^-?[\d,]+(\.\d+)?%?$/

/** The agent's output as a CSV-style table: sticky header, scrolls inside its own box, downloadable. */
export function CsvPreview({ tables, runId }: { tables: ResultTable[]; runId: string }) {
  const [i, setI] = useState(0)
  const [busy, setBusy] = useState(false)
  const t = tables[Math.min(i, tables.length - 1)]
  if (!t) return null
  const save = async () => {
    setBusy(true)
    try { await download(`/runs/${runId}/tables/${i}/download`, 'result.csv') } catch (e: any) { toast.error(e.message) } finally { setBusy(false) }
  }
  const shown = t.rows.length
  return (
    <section className="card overflow-hidden" aria-label="Analysis result">
      <div className="px-5 pt-4 flex flex-wrap items-center gap-3">
        <h2 className="text-[15px] font-semibold flex items-center gap-2"><FileSpreadsheet className="h-4 w-4 text-f-data" aria-hidden />Result preview</h2>
        <span className="text-xs text-ink-3">CSV · {t.total_rows} row{t.total_rows !== 1 ? 's' : ''} · {t.columns.length} columns</span>
        <button className="btn-secondary btn-sm ml-auto" onClick={save} disabled={busy}>{busy ? <Spinner /> : <Download className="h-3.5 w-3.5" />}Download CSV</button>
      </div>
      {tables.length > 1 && (
        <div className="px-5 pt-3">
          <Tabs value={String(i)} onChange={v => setI(Number(v))} items={tables.map((x, n) => ({ value: String(n), label: x.title }))} />
        </div>
      )}
      <div className={clsx('px-5 pb-5', tables.length > 1 ? '' : 'pt-3')}>
        <div className="overflow-auto thin-scroll max-h-[420px] rounded-lg border border-line" tabIndex={0} role="region" aria-label={`${t.title} table`}>
          <table className="w-full text-[13px]">
            <caption className="sr-only">{t.title}</caption>
            <thead className="sticky top-0 bg-paper z-10">
              <tr>{t.columns.map(c => <th key={c} scope="col" className="text-left font-semibold text-ink-2 px-3 py-2 whitespace-nowrap border-b border-line">{c}</th>)}</tr>
            </thead>
            <tbody>
              {t.rows.map((r, n) => (
                <tr key={n} className="border-t border-line first:border-t-0 odd:bg-transparent even:bg-paper/50">
                  {t.columns.map(c => {
                    const v = r[c] ?? ''
                    return <td key={c} className={clsx('px-3 py-1.5 whitespace-nowrap max-w-[260px] truncate', NUMERIC.test(v) && 'text-right tabular')} title={v}>{v}</td>
                  })}
                </tr>
              ))}
              {!shown && <tr><td colSpan={t.columns.length} className="px-3 py-6 text-center text-ink-3">No rows to show.</td></tr>}
            </tbody>
          </table>
        </div>
        <p className="mt-2 text-2xs text-ink-3">Showing {shown} of {t.total_rows} rows.{t.total_rows > shown ? ' Download the CSV for all of them.' : ''}</p>
      </div>
    </section>
  )
}

/** Other uploaded files that relate to this analysis, with the search prompt the agent wrote — editable. */
export function RelatedFiles({ agentId, initial, suggested, saved }: { agentId: string; initial: Recommendations; suggested: string; saved?: string }) {
  const nav = useNavigate()
  const id = useId()
  const [text, setText] = useState(initial.prompt)
  const [searched, setSearched] = useState(initial.prompt)
  const [results, setResults] = useState(initial.results)
  const [scanned, setScanned] = useState(initial.scanned)
  const [busy, setBusy] = useState<'search' | 'save' | null>(null)
  const [keptPrompt, setKeptPrompt] = useState(saved ?? (initial.edited ? initial.prompt : ''))
  const [open, setOpen] = useState<string | null>(null)


  const clean = text.replace(/\s+/g, ' ').trim()
  const tooShort = clean.length < 3
  const search = async () => {
    if (tooShort) return
    setBusy('search')
    try {
      const r = await api<{ prompt: string; results: Recommendations['results']; scanned: number }>(`/agents/${agentId}/recommend`, { body: { prompt: clean } })
      setResults(r.results); setScanned(r.scanned); setSearched(r.prompt); setOpen(null)
    } catch (e: any) { toast.error(e.message) } finally { setBusy(null) }
  }
  const keep = async () => {
    if (tooShort) return
    setBusy('save')
    try {
      const r = await api<{ current: string }>(`/agents/${agentId}/search-prompt`, { method: 'PUT', body: { prompt: clean } })
      setKeptPrompt(r.current === suggested ? '' : r.current)
      toast.success('Saved — future runs will search with this prompt')
    } catch (e: any) { toast.error(e.message) } finally { setBusy(null) }
  }
  const reset = async () => {
    setText(suggested)
    if (keptPrompt) {
      try { await api(`/agents/${agentId}/search-prompt`, { method: 'DELETE' }); setKeptPrompt('') } catch (e: any) { toast.error(e.message); return }
    }
    setBusy('search')
    try {
      const r = await api<{ prompt: string; results: Recommendations['results']; scanned: number }>(`/agents/${agentId}/recommend`, { body: { prompt: suggested } })
      setResults(r.results); setScanned(r.scanned); setSearched(r.prompt)
    } catch (e: any) { toast.error(e.message) } finally { setBusy(null) }
  }

  return (
    <section className="card p-5" aria-label="Recommended files">
      <h2 className="text-[15px] font-semibold flex items-center gap-2"><Sparkles className="h-4 w-4 text-f-knowledge" aria-hidden />Recommended files</h2>
      <p className="mt-1 text-[13px] text-ink-2">Files you uploaded earlier that relate to this analysis, ranked by relevance.</p>

      <div className="mt-4">
        <label htmlFor={id} className="text-[12.5px] font-semibold text-ink-2">Search prompt</label>
        <textarea id={id} className="textarea mt-1.5 text-[13.5px]" rows={3} maxLength={300} value={text} onChange={e => setText(e.target.value)}
          onKeyDown={e => { if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') search() }}
          aria-describedby={`${id}-hint`} />
        <div id={`${id}-hint`} className="mt-1 flex flex-wrap items-center gap-x-3 text-2xs text-ink-3">
          <span>Jerry wrote this from your file. Make it more specific, then search.</span>
          <span className="tabular ml-auto">{clean.length}/300</span>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          <button className="btn-primary btn-sm" onClick={search} disabled={!!busy || tooShort}>{busy === 'search' ? <Spinner /> : <Search className="h-3.5 w-3.5" />}Search with this prompt</button>
          <button className="btn-secondary btn-sm" onClick={keep} disabled={!!busy || tooShort || clean === (keptPrompt || suggested)} title="Use this prompt on every future run">{busy === 'save' ? <Spinner /> : <Save className="h-3.5 w-3.5" />}Save for future runs</button>
          <button className="btn-ghost btn-sm" onClick={reset} disabled={!!busy || (clean === suggested && !keptPrompt)}><RotateCcw className="h-3.5 w-3.5" />Reset to suggested</button>
        </div>
      </div>

      <div className="mt-5" aria-live="polite">
        {!results.length ? (
          <EmptyState icon={<FileSpreadsheet className="h-5 w-5" />} title={scanned ? 'No related files found' : 'No other files yet'}
            body={scanned ? 'Nothing you uploaded matches this prompt. Try different words, or upload more files in Data files.' : 'Upload more CSV files in Data files and they’ll be recommended here when they relate to an analysis.'} />
        ) : (
          <ul className="space-y-3">
            {results.map(f => (
              <li key={f.id} className="rounded-lg border border-line p-3.5">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                  <span className="text-[14px] font-semibold">{f.name}</span>
                  <span className="text-2xs font-semibold uppercase rounded px-1.5 h-5 inline-flex items-center bg-ink/[0.06] text-ink-2">{f.kind}</span>
                  <span className="text-xs text-ink-3">{f.row_count} rows · {f.column_count} columns</span>
                  <span className="ml-auto text-xs font-semibold text-f-knowledge tabular" title="How well this file matches">{f.score}% match</span>
                </div>
                <ul className="mt-2 space-y-0.5 text-[13px] text-ink-2 list-disc pl-5">{f.reasons.map(r => <li key={r}>{r}</li>)}</ul>
                <div className="mt-2.5 flex flex-wrap gap-2">
                  <button className="btn-secondary btn-sm" aria-expanded={open === f.id} onClick={() => setOpen(open === f.id ? null : f.id)}>{open === f.id ? 'Hide preview' : 'Preview'}</button>
                  <button className="btn-ghost btn-sm" onClick={() => nav('/studio', { state: { prompt: `Analyse my ${f.name} CSV and show me the results, then recommend related files.` } })}>Analyse this too</button>
                </div>
                {open === f.id && (
                  <div className="mt-2.5 overflow-auto thin-scroll rounded-lg border border-line" tabIndex={0} role="region" aria-label={`Preview of ${f.name}`}>
                    <table className="w-full text-xs">
                      <thead className="bg-paper"><tr>{f.columns.map(c => <th key={c} scope="col" className="text-left font-semibold text-ink-2 px-2.5 py-1.5 whitespace-nowrap">{c}</th>)}</tr></thead>
                      <tbody>{f.sample.map((r, n) => <tr key={n} className="border-t border-line">{f.columns.map(c => <td key={c} className="px-2.5 py-1.5 whitespace-nowrap max-w-[180px] truncate">{r[c]}</td>)}</tr>)}</tbody>
                    </table>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        <p className="mt-3 text-2xs text-ink-3">Searched {scanned} other file{scanned !== 1 ? 's' : ''} for “{searched}”.</p>
      </div>
    </section>
  )
}
