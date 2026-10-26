import clsx from 'clsx'
import { AnimatePresence, motion, useMotionValue, useTransform, type PanInfo } from 'framer-motion'
import { AlertTriangle, ArrowLeft, BookOpen, Check, ShieldCheck, Undo2, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { toast } from 'sonner'
import { ErrorNote, Skeleton, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { BG, HEX } from '../lib/fields'
import { useApi } from '../lib/hooks'
import type { Approval, ApprovalItem } from '../lib/types'

type Status = 'pending' | 'approved' | 'rejected'
const SWIPE_PX = 110

/** Phone-first approval: one draft per screen, swipe right to approve and left
 *  to reject, with large buttons for the same. Decisions go to the same
 *  endpoint as the desktop review, so every server-side safety check applies. */
export function SwipeReview() {
  const { approvalId } = useParams()
  const nav = useNavigate()
  const ap = useApi<Approval>(`/approvals/${approvalId}`)
  const [decs, setDecs] = useState<Record<number, Status>>({})
  const [history, setHistory] = useState<number[]>([])
  const [exitDir, setExitDir] = useState(0)
  const [submitting, setSubmitting] = useState(false)
  const items = ap.data?.items || []

  useEffect(() => {
    if (!ap.data?.items) return
    setDecs(Object.fromEntries(ap.data.items.map(it => [it.id, it.status])))
    setHistory([])
  }, [ap.data?.id, ap.data?.status]) // eslint-disable-line

  const queue = useMemo(() => items.filter(it => decs[it.id] === 'pending'), [items, decs])
  const blocked = items.filter(it => it.status === 'rejected' && it.flags.some(f => f.level === 'error'))
  const approved = items.filter(it => decs[it.id] === 'approved').length
  const rejected = items.filter(it => decs[it.id] === 'rejected').length
  const cur = queue[0]
  const done = items.length - queue.length

  const decide = (status: Exclude<Status, 'pending'>) => {
    if (!cur) return
    setExitDir(status === 'approved' ? 1 : -1)
    setDecs(d => ({ ...d, [cur.id]: status }))
    setHistory(h => [...h, cur.id])
    navigator.vibrate?.(12)
  }
  const undo = () => {
    const last = history[history.length - 1]
    if (last == null) return
    setExitDir(0)
    setDecs(d => ({ ...d, [last]: 'pending' }))
    setHistory(h => h.slice(0, -1))
  }
  const submit = async () => {
    if (!ap.data) return
    setSubmitting(true)
    try {
      await api(`/approvals/${ap.data.id}/decide`, { body: { decisions: items.map(it => ({ id: it.id, status: decs[it.id] })) } })
      toast.success(`Sending ${approved} email${approved === 1 ? '' : 's'} · ${rejected} rejected`)
      nav(`/agents/${ap.data.agent_id}/runs/${ap.data.execution_id}`)
    } catch (e: any) { toast.error(e.message) } finally { setSubmitting(false) }
  }

  if (ap.error) return <Shell><ErrorNote message={ap.error} onRetry={ap.reload} /></Shell>
  if (!ap.data) return <Shell><Skeleton className="h-8 w-48" /><Skeleton className="mt-4 h-[60vh] w-full rounded-2xl" /></Shell>
  const a = ap.data

  if (a.status !== 'pending' || a.can_decide === false) {
    return (
      <Shell back={`/approvals/${a.id}`}>
        <div className="card p-5 mt-2">
          <h1 className="text-[20px] font-semibold">{a.status !== 'pending' ? 'Already decided' : 'Not yours to approve'}</h1>
          <p className="mt-2 text-[14px] text-ink-2">{a.status !== 'pending' ? `${a.decided_by || 'Someone'} decided these drafts.` : a.blocked_reason}</p>
          <Link to={`/approvals/${a.id}`} className="btn-secondary mt-4 w-full">Open the full review</Link>
        </div>
      </Shell>
    )
  }

  return (
    <Shell back={`/approvals/${a.id}`} title={a.agent_name || a.title}
      progress={<span className="tabular">{Math.min(done + 1, items.length)} of {items.length}</span>}>
      <div className="h-1.5 rounded-full bg-line overflow-hidden" aria-hidden>
        <div className="h-full bg-brand transition-[width] duration-300" style={{ width: `${(done / Math.max(items.length, 1)) * 100}%` }} />
      </div>

      <div className="relative mt-4 flex-1 min-h-[52vh]">
        <AnimatePresence custom={exitDir} initial={false}>
          {cur ? (
            <DraftCard key={cur.id} item={cur} onDecide={decide} exitDir={exitDir} />
          ) : (
            <motion.div key="summary" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="card p-6 text-center">
              <ShieldCheck className="h-10 w-10 mx-auto" style={{ color: HEX.action }} />
              <h1 className="mt-3 text-[22px] font-semibold">All drafts decided</h1>
              <div className="mt-4 flex justify-center gap-6 text-[15px] tabular">
                <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-full bg-f-action" />{approved} approved</span>
                <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-full bg-f-approval" />{rejected} rejected</span>
              </div>
              {blocked.length > 0 && (
                <p className="mt-4 text-[13px] text-ink-2">{blocked.length} draft{blocked.length === 1 ? ' was' : 's were'} blocked by a safety check.{' '}
                  <Link to={`/approvals/${a.id}`} className="font-semibold text-brand">Fix on the full review</Link></p>
              )}
              <p className="mt-4 text-[13px] text-ink-3">Nothing is sent until you tap the button below.</p>
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      <div className="sticky bottom-0 -mx-4 mt-4 px-4 pt-3 pb-[max(12px,env(safe-area-inset-bottom))] bg-paper/95 backdrop-blur border-t border-line">
        {cur ? (
          <div className="grid grid-cols-[1fr_auto_1fr] items-center gap-3">
            <button className="h-14 rounded-2xl text-[16px] font-semibold flex items-center justify-center gap-2 border-2 active:scale-[0.98] transition-transform"
              style={{ borderColor: HEX.approval, color: HEX.approval, background: BG.approval }} onClick={() => decide('rejected')}>
              <X className="h-5 w-5" strokeWidth={2.5} />Reject
            </button>
            <button className="h-12 w-12 rounded-full grid place-items-center border border-line-strong bg-surface text-ink-2 disabled:opacity-40"
              aria-label="Undo last decision" disabled={!history.length} onClick={undo}><Undo2 className="h-5 w-5" /></button>
            <button className="h-14 rounded-2xl text-[16px] font-semibold flex items-center justify-center gap-2 text-white on-fill active:scale-[0.98] transition-transform"
              style={{ background: HEX.action }} onClick={() => decide('approved')}>
              <Check className="h-5 w-5" strokeWidth={2.5} />Approve
            </button>
          </div>
        ) : (
          <div className="flex gap-3">
            <button className="h-14 w-14 shrink-0 rounded-2xl grid place-items-center border border-line-strong bg-surface text-ink-2 disabled:opacity-40"
              aria-label="Undo last decision" disabled={!history.length} onClick={undo}><Undo2 className="h-5 w-5" /></button>
            <button className="btn-primary flex-1 h-14 rounded-2xl text-[16px]" disabled={submitting} onClick={submit}>
              {submitting ? <Spinner /> : <Check className="h-5 w-5" />}
              {approved ? `Send ${approved} approved` : 'Submit — send nothing'}
            </button>
          </div>
        )}
        {cur && <p className="mt-2 text-center text-xs text-ink-3">Swipe right to approve, left to reject</p>}
      </div>
    </Shell>
  )
}

function DraftCard({ item, onDecide, exitDir }: { item: ApprovalItem; onDecide: (s: 'approved' | 'rejected') => void; exitDir: number }) {
  const x = useMotionValue(0)
  const rotate = useTransform(x, [-240, 240], [-8, 8])
  const approveOpacity = useTransform(x, [20, SWIPE_PX], [0, 1])
  const rejectOpacity = useTransform(x, [-SWIPE_PX, -20], [1, 0])
  const p = item.payload
  const warnings = item.flags.filter(f => f.level !== 'error')

  const onDragEnd = (_: unknown, info: PanInfo) => {
    if (info.offset.x > SWIPE_PX || info.velocity.x > 600) onDecide('approved')
    else if (info.offset.x < -SWIPE_PX || info.velocity.x < -600) onDecide('rejected')
  }

  return (
    <motion.article
      className="card absolute inset-0 flex flex-col overflow-hidden touch-pan-y cursor-grab active:cursor-grabbing"
      style={{ x, rotate }} drag="x" dragSnapToOrigin dragElastic={0.7} onDragEnd={onDragEnd}
      initial={{ opacity: 0, scale: 0.96, y: 10 }} animate={{ opacity: 1, scale: 1, y: 0 }}
      exit={{ x: exitDir * 480, opacity: 0, rotate: exitDir * 12, transition: { duration: 0.22 } }}
      aria-label={`Draft to ${p.to_name}`}>
      <motion.span style={{ opacity: approveOpacity, color: HEX.action, borderColor: HEX.action }}
        className="pointer-events-none absolute top-5 left-5 z-10 -rotate-12 rounded-lg border-[3px] px-3 py-1 text-[18px] font-bold tracking-wide bg-surface/90">APPROVE</motion.span>
      <motion.span style={{ opacity: rejectOpacity, color: HEX.approval, borderColor: HEX.approval }}
        className="pointer-events-none absolute top-5 right-5 z-10 rotate-12 rounded-lg border-[3px] px-3 py-1 text-[18px] font-bold tracking-wide bg-surface/90">REJECT</motion.span>

      <header className="px-5 pt-5 pb-3 border-b border-line">
        <div className="text-[18px] font-semibold leading-tight">{p.to_name}</div>
        <div className="mt-0.5 text-[13px] text-ink-3 truncate">{p.to}{p.row?.Company ? ` · ${p.row.Company}` : ''}</div>
        {(p as any).touch > 1 && <span className="mt-2 text-2xs font-semibold text-f-memory bg-f-memorybg h-5 px-1.5 rounded inline-flex items-center">Follow-up #{(p as any).touch} · no reply yet</span>}
      </header>
      {warnings.length > 0 && (
        <div className="px-5 py-2.5 border-b border-line bg-f-triggerbg/60 text-[13px] space-y-1">
          {warnings.map((f, i) => <div key={i} className="flex items-center gap-1.5"><AlertTriangle className="h-3.5 w-3.5 shrink-0" />{f.text}</div>)}
        </div>
      )}
      <div className="flex-1 overflow-y-auto thin-scroll px-5 py-4">
        <div className="text-[15px] font-semibold">{p.subject}</div>
        <p className="mt-3 whitespace-pre-wrap text-[15px] leading-relaxed text-ink">{p.body}</p>
        {p.citations?.map((c, i) => (
          <div key={i} className={clsx('mt-4 rounded-lg border border-line p-3 text-[13px]')}>
            <div className="flex items-center gap-1.5 text-xs font-semibold" style={{ color: HEX.knowledge }}><BookOpen className="h-3.5 w-3.5" />Grounded in {c.source_title}{c.section && ` › ${c.section}`}</div>
            <p className="mt-1 text-ink-2 line-clamp-3">{c.text}</p>
          </div>
        ))}
      </div>
    </motion.article>
  )
}

function Shell({ children, back = '/approvals', title, progress }: { children: React.ReactNode; back?: string; title?: string; progress?: React.ReactNode }) {
  return (
    <div className="min-h-[100dvh] bg-paper flex flex-col">
      <div className="mx-auto w-full max-w-[480px] flex-1 flex flex-col px-4 pt-3">
        <div className="flex items-center gap-3 h-11">
          <Link to={back} className="h-9 w-9 -ml-2 grid place-items-center rounded-lg text-ink-2 hover:bg-ink/5" aria-label="Back to the full review"><ArrowLeft className="h-5 w-5" /></Link>
          <span className="flex-1 min-w-0 truncate text-[14px] font-semibold">{title}</span>
          {progress && <span className="text-[13px] text-ink-2">{progress}</span>}
        </div>
        {children}
      </div>
    </div>
  )
}
