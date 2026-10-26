import { Archive, Ban, Building2, Copy, CreditCard, Cpu, Lock, Mail, RefreshCw, RotateCcw, ShieldCheck, Webhook, Wrench, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { TOOL_ICON } from '../components/WorkflowGraph'
import { ErrorNote, Modal, PageHeader, Skeleton, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { BG, CATEGORY_FIELD, HEX } from '../lib/fields'
import { dateTime } from '../lib/format'
import { useAuth } from '../lib/auth'
import { useApi } from '../lib/hooks'

type S = {
  org: { name: string }; is_admin: boolean
  policy: { require_approval_external: boolean; require_approval_internal: boolean; max_emails_per_run: number; four_eyes: boolean }
  smtp: { enabled?: boolean; host?: string; port?: number; username?: string; password?: string; from_email?: string; from_name?: string; read_replies?: boolean }
  inbox: { last_synced_at: string | null; last_error: string | null; last_counts: Record<string, number> }
  workspace: { name: string; minutes_per_email: number; meeting_times: string[]; meeting_minutes: number; audit_retention_days: number }
  engine: { provider: string; model: string | null; enabled: boolean; usage?: { requests: number; daily_cap: number; minute_cap: number; input_tokens: number; output_tokens: number } }
  inbound_key: string | null
  tools: { name: string; label: string; category: string; description: string; sensitive: boolean; integration: string }[]
}

function Toggle({ checked, onChange, disabled, label }: { checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; label: string }) {
  return (
    <button role="switch" aria-checked={checked} aria-label={label} disabled={disabled} onClick={() => onChange(!checked)}
      className={`relative h-6 w-11 rounded-full transition-colors shrink-0 disabled:opacity-50 ${checked ? 'bg-f-action' : 'bg-line-strong'}`}>
      <span className={`absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform ${checked ? 'translate-x-5' : ''}`} />
    </button>
  )
}

export function SettingsPage() {
  const s = useApi<S>('/settings')
  const { user, refresh } = useAuth()
  const [smtp, setSmtp] = useState<S['smtp']>({})
  const [saving, setSaving] = useState(false)
  const [reset, setReset] = useState(false)
  const [resetting, setResetting] = useState(false)
  const [testing, setTesting] = useState(false)
  const sendTest = async () => {
    setTesting(true)
    try { const r = await api<{ to: string }>('/settings/test-email', { method: 'POST' }); toast.success(`Test email sent to ${r.to}. Check your inbox.`) }
    catch (e: any) { toast.error(e.message) } finally { setTesting(false) }
  }
  const [syncing, setSyncing] = useState(false)
  const checkReplies = async () => {
    setSyncing(true)
    try {
      const r = await api<{ replies: number; bounces: number; checked: number }>('/mail/sync', { method: 'POST' })
      toast.success(r.replies || r.bounces
        ? `Found ${r.replies} repl${r.replies === 1 ? 'y' : 'ies'}${r.bounces ? ` and ${r.bounces} bounce${r.bounces === 1 ? '' : 's'}` : ''}. See Replies.`
        : 'No new replies.')
      s.reload()
    } catch (e: any) { toast.error(e.message); s.reload() } finally { setSyncing(false) }
  }
  const [ws, setWs] = useState<S['workspace'] | null>(null)
  useEffect(() => { if (s.data) { setSmtp({ port: 587, ...s.data.smtp }); setWs(s.data.workspace) } }, [s.data])

  const patch = async (body: any, msg: string) => {
    setSaving(true)
    try { s.setData(await api<S>('/settings', { method: 'PATCH', body })); toast.success(msg) } catch (e: any) { toast.error(e.message) } finally { setSaving(false) }
  }
  const doReset = async () => {
    setResetting(true)
    try { await api('/demo/reset', { method: 'POST' }); toast.success('Demo workspace reset'); setTimeout(() => window.location.assign('/'), 400) } catch (e: any) { toast.error(e.message); setResetting(false) }
  }

  if (s.error) return <ErrorNote message={s.error} onRetry={s.reload} />
  if (!s.data) return <Skeleton className="h-96" />
  const d = s.data
  const admin = d.is_admin

  return (
    <div className="max-w-[900px]">
      <PageHeader title="Settings" subtitle={`Workspace rules for ${d.org.name}. ${admin ? '' : 'Only admins can change these.'}`} />
      {ws && (
        <section className="card p-5 mb-5">
          <h2 className="flex items-center gap-2 text-[16px] font-semibold"><Building2 className="h-4 w-4 text-brand" />Workspace</h2>
          <p className="mt-1 text-[13px] text-ink-2">Your company’s name and the defaults agents use. Changes apply straight away.</p>
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            <div><label className="label" htmlFor="ws-name">Workspace name</label>
              <input id="ws-name" className="input" value={ws.name} disabled={!admin} onChange={e => setWs({ ...ws, name: e.target.value })} />
              <p className="mt-1 text-xs text-ink-3">Shown on the sign-in page and in email signatures.</p></div>
            <div><label className="label" htmlFor="ws-min">Minutes to write one email by hand</label>
              <input id="ws-min" type="number" min={0} max={240} className="input tabular" value={ws.minutes_per_email} disabled={!admin} onChange={e => setWs({ ...ws, minutes_per_email: Number(e.target.value) })} />
              <p className="mt-1 text-xs text-ink-3">Used for the “time saved” estimate on Home and Insights.</p></div>
            <div><label className="label" htmlFor="ws-t1">Call times suggested replies offer</label>
              <div className="flex gap-2">
                {[0, 1].map(i => <input key={i} id={i ? undefined : 'ws-t1'} aria-label={`Call time ${i + 1}`} type="time" className="input tabular" value={ws.meeting_times[i] || ''} disabled={!admin}
                  onChange={e => { const t = [...ws.meeting_times]; t[i] = e.target.value; setWs({ ...ws, meeting_times: t.filter(Boolean) }) }} />)}
              </div>
              <p className="mt-1 text-xs text-ink-3">Offered on the next working days, with real dates.</p></div>
            <div><label className="label" htmlFor="ws-len">Call length (minutes)</label>
              <input id="ws-len" type="number" min={5} max={180} className="input tabular" value={ws.meeting_minutes} disabled={!admin} onChange={e => setWs({ ...ws, meeting_minutes: Number(e.target.value) })} /></div>
            <div><label className="label" htmlFor="ws-ret">Keep the activity log for (days)</label>
              <input id="ws-ret" type="number" min={30} max={3650} className="input tabular" value={ws.audit_retention_days} disabled={!admin} onChange={e => setWs({ ...ws, audit_retention_days: Number(e.target.value) })} />
              <p className="mt-1 text-xs text-ink-3">Older entries are removed each night. Between 30 and 3650 days; download the log first if you need a copy.</p></div>
          </div>
          {admin && <button className="btn-primary mt-4" disabled={saving || ws.name.trim().length < 2} onClick={async () => { await patch({ workspace: ws }, 'Workspace saved'); refresh() }}>{saving ? <Spinner /> : null}Save workspace</button>}
        </section>
      )}

      <section className="card p-5">
        <h2 className="flex items-center gap-2 text-[16px] font-semibold"><ShieldCheck className="h-4 w-4" style={{ color: HEX.approval }} />Safety policy</h2>
        <div className="mt-4 divide-y divide-line">
          <div className="flex items-start gap-4 py-3">
            <div className="flex-1"><div className="text-[14px] font-semibold">Approve emails to people outside the company</div><div className="text-[13px] text-ink-2">Every agent must stop and show drafts to a person before emailing customers, candidates or vendors. Strongly recommended.</div></div>
            <Toggle label="Approve external emails" checked={d.policy.require_approval_external} disabled={!admin || saving} onChange={v => patch({ policy: { require_approval_external: v } }, v ? 'External emails now need approval' : 'External approval turned off')} />
          </div>
          <div className="flex items-start gap-4 py-3">
            <div className="flex-1"><div className="text-[14px] font-semibold">Approve internal emails too</div><div className="text-[13px] text-ink-2">Also require approval for reports and emails to colleagues at your own domain.</div></div>
            <Toggle label="Approve internal emails" checked={d.policy.require_approval_internal} disabled={!admin || saving} onChange={v => patch({ policy: { require_approval_internal: v } }, 'Policy updated')} />
          </div>
          <div className="flex items-start gap-4 py-3">
            <div className="flex-1"><div className="text-[14px] font-semibold">Four-eyes approval</div><div className="text-[13px] text-ink-2">The person who built an agent can’t approve its emails — a second person must. Set each agent’s approver on its page.</div></div>
            <Toggle label="Four-eyes approval" checked={!!d.policy.four_eyes} disabled={!admin || saving} onChange={v => patch({ policy: { four_eyes: v } }, v ? 'A second person must now approve' : 'Four-eyes rule turned off')} />
          </div>
          <div className="flex items-center gap-4 py-3">
            <div className="flex-1"><div className="text-[14px] font-semibold">Most emails per run</div><div className="text-[13px] text-ink-2">A run never drafts more than this. The rest are picked up on the next run.</div></div>
            <input type="number" min={1} max={500} aria-label="Most emails per run" defaultValue={d.policy.max_emails_per_run} disabled={!admin} className="input w-24 h-9 tabular"
              onBlur={e => { const v = Number(e.target.value); if (v && v !== d.policy.max_emails_per_run) patch({ policy: { max_emails_per_run: v } }, `Limit set to ${v}`) }} />
          </div>
        </div>
        <p className="mt-2 text-xs text-ink-3">Policy changes apply the next time an agent is built or edited.</p>
      </section>

      <section className="card p-5 mt-5">
        <h2 className="flex items-center gap-2 text-[16px] font-semibold"><Mail className="h-4 w-4" style={{ color: HEX.output }} />Email delivery</h2>
        <p className="mt-1 text-[13px] text-ink-2">{smtp.enabled ? 'Approved emails are delivered through your SMTP server.' : 'Sandbox mode: approved emails are stored in the Outbox and never leave this machine. Ideal for demos and pilots.'}</p>
        <div className="mt-4 flex items-center gap-3"><Toggle label="Use SMTP" checked={!!smtp.enabled} disabled={!admin} onChange={v => setSmtp(x => ({ ...x, enabled: v }))} /><span className="text-[13.5px] font-semibold">Deliver real email via SMTP</span></div>
        {smtp.enabled && (
          <div className="mt-4 grid gap-3 sm:grid-cols-2">
            {([['host', 'SMTP host', 'smtp.gmail.com'], ['port', 'Port', '587'], ['username', 'Username', ''], ['password', 'Password or app password', ''], ['from_email', 'From address', 'sales@yourcompany.com'], ['from_name', 'From name', `${user?.name.split(' ')[0] || 'Your name'} at ${d.org.name}`]] as const).map(([k, l, ph]) => (
              <div key={k}><label className="label" htmlFor={k}>{l}</label>
                <input id={k} className="input" type={k === 'password' ? 'password' : k === 'port' ? 'number' : 'text'} placeholder={ph} value={(smtp as any)[k] ?? ''} disabled={!admin}
                  onChange={e => setSmtp(x => ({ ...x, [k]: k === 'port' ? Number(e.target.value) : e.target.value }))} /></div>
            ))}
            <div className="sm:col-span-2 flex items-start gap-3 rounded-lg border border-line p-3">
              <Toggle label="Read replies from this mailbox" checked={!!smtp.read_replies} disabled={!admin} onChange={v => setSmtp(x => ({ ...x, read_replies: v }))} />
              <div>
                <div className="text-[13.5px] font-semibold">Read replies from this mailbox</div>
                <div className="text-[13px] text-ink-2">Every 5 minutes, new replies to your agents’ emails are sorted into Replies, and bounced addresses go on the do-not-contact list. Uses the same username and app password over IMAP. Nothing in the mailbox is changed or marked read.</div>
              </div>
            </div>
          </div>
        )}
        {admin && <div className="mt-4 flex flex-wrap items-center gap-2">
          <button className="btn-primary" disabled={saving} onClick={() => patch({ smtp: { enabled: false, host: '', port: 587, username: '', from_email: '', from_name: '', ...smtp } }, smtp.enabled ? 'SMTP saved' : 'Using sandbox delivery')}>{saving ? <Spinner /> : null}Save delivery settings</button>
          {d.smtp.enabled && <button className="btn-secondary" disabled={testing || saving} onClick={sendTest}>{testing ? <Spinner /> : <Mail className="h-4 w-4" />}Send test email to me</button>}
        </div>}
        {admin && d.smtp.enabled && <p className="mt-2 text-xs text-ink-3">The test goes to your own address through the saved settings. Save first if you changed anything.</p>}
        {d.smtp.enabled && d.smtp.read_replies && (
          <div className={`mt-4 flex flex-wrap items-center gap-3 rounded-lg px-3 py-2.5 text-[13px] ${d.inbox.last_error ? 'bg-f-approvalbg/60' : 'bg-paper border border-line'}`}>
            <span className="flex-1 min-w-0">
              {d.inbox.last_error
                ? <>Couldn’t read the mailbox: {d.inbox.last_error}</>
                : d.inbox.last_synced_at
                  ? <>Mailbox last checked {dateTime(d.inbox.last_synced_at)}{d.inbox.last_counts.reply ? ` · ${d.inbox.last_counts.reply} new repl${d.inbox.last_counts.reply === 1 ? 'y' : 'ies'}` : ''}.</>
                  : <>Not checked yet. The first check reads the last 14 days.</>}
            </span>
            {admin && <button className="btn-secondary btn-sm" disabled={syncing} onClick={checkReplies}>{syncing ? <Spinner /> : <RefreshCw className="h-3.5 w-3.5" />}Check for replies now</button>}
          </div>
        )}
      </section>

      <DoNotContact />

      {d.inbound_key && (
        <section className="card p-5 mt-5">
          <h2 className="flex items-center gap-2 text-[16px] font-semibold"><Webhook className="h-4 w-4 text-ink-2" />Inbound replies</h2>
          <p className="mt-1 text-[13px] text-ink-2">Point your email provider’s inbound-parse webhook (SendGrid, Mailgun, Postmark) here so replies are sorted automatically. In sandbox mode, use “Simulate a reply” in the Outbox.</p>
          <div className="mt-3 grid gap-2 text-[13px]">
            {[['POST', `${window.location.origin}/api/inbound/email`], ['Header', `X-AgentJerry-Key: ${d.inbound_key}`], ['Body (JSON)', '{ "from_email", "from_name", "subject", "text" }']].map(([k, v]) => (
              <div key={k} className="flex items-center gap-3 rounded-lg bg-paper border border-line px-3 py-2">
                <span className="w-24 shrink-0 text-xs font-semibold text-ink-3">{k}</span>
                <code className="flex-1 min-w-0 truncate text-xs">{v}</code>
                <button className="btn-ghost btn-sm !px-2" aria-label={`Copy ${k}`} onClick={() => { navigator.clipboard?.writeText(v); toast('Copied') }}><Copy className="h-3.5 w-3.5" /></button>
              </div>
            ))}
          </div>
        </section>
      )}

      <section className="card p-5 mt-5">
        <h2 className="flex items-center gap-2 text-[16px] font-semibold"><Cpu className="h-4 w-4 text-brand" />AI engine</h2>
        <p className="mt-1 text-[13.5px]">{d.engine.provider === 'gemini'
          ? <>The <b>offline engine</b> handles every sentence it understands. <b>{d.engine.model}</b> (Google Gemini, free tier) is asked only when it can’t. Drafts and replies stay offline to save the free allowance.</>
          : d.engine.enabled ? <>Using <b>{d.engine.model}</b> for understanding and writing, with the offline engine as an automatic fallback.</>
          : <>Using the <b>offline engine</b>: deterministic understanding and grounded templates, no internet needed. Add <code className="text-xs bg-paper px-1 rounded">GEMINI_API_KEY</code> (free) or <code className="text-xs bg-paper px-1 rounded">ANTHROPIC_API_KEY</code> to <code className="text-xs bg-paper px-1 rounded">backend/.env</code> to use AI.</>}</p>
        {d.engine.usage && (
          <div className="mt-3 max-w-[420px]">
            <div className="flex justify-between text-[13px]"><span>AI requests today</span><span className="tabular text-ink-2">{d.engine.usage.requests} of {d.engine.usage.daily_cap}</span></div>
            <div className="mt-1 h-1.5 rounded-full bg-line overflow-hidden" role="progressbar" aria-label="AI requests today" aria-valuenow={d.engine.usage.requests} aria-valuemin={0} aria-valuemax={d.engine.usage.daily_cap}>
              <div className="h-full rounded-full bg-f-knowledge" style={{ width: `${Math.min(100, (d.engine.usage.requests / Math.max(1, d.engine.usage.daily_cap)) * 100)}%` }} /></div>
            <p className="mt-1 text-xs text-ink-3">At most {d.engine.usage.minute_cap} a minute and {d.engine.usage.daily_cap} a day, well inside Google’s free tier. Past the cap the offline engine answers, so nothing stops working. {(d.engine.usage.input_tokens + d.engine.usage.output_tokens).toLocaleString('en-IN')} tokens today.</p>
          </div>
        )}
        <p className="mt-1 text-xs text-ink-3">Either way, the AI only proposes. Validation, safety checks and execution are deterministic code.</p>
      </section>

      <section className="card p-5 mt-5">
        <h2 className="flex items-center gap-2 text-[16px] font-semibold"><Wrench className="h-4 w-4 text-ink-2" />Tools agents can use</h2>
        <p className="mt-1 text-[13px] text-ink-2">Agents can only take these actions. Sensitive tools always sit behind the safety policy.</p>
        <ul className="mt-4 grid gap-2 sm:grid-cols-2">
          {d.tools.map(t => { const f = CATEGORY_FIELD[t.category] || 'action'; const I = TOOL_ICON[t.name]; return (
            <li key={t.name} className="flex items-start gap-3 rounded-lg border border-line p-3">
              <span className="h-8 w-8 rounded-lg grid place-items-center shrink-0" style={{ background: BG[f], color: HEX[f] }}>{I && <I className="h-4 w-4" />}</span>
              <span className="min-w-0"><span className="flex items-center gap-1.5 text-[13.5px] font-semibold">{t.label}{t.sensitive && <Lock className="h-3 w-3 text-f-approval" />}</span><span className="block text-xs text-ink-2">{t.description}</span></span>
            </li>) })}
        </ul>
      </section>

      <PlanUsage admin={admin} />
      {admin && <Backups />}

      {admin && (
        <section className="card p-5 mt-5 flex flex-wrap items-center gap-3">
          <div className="flex-1 min-w-[240px]"><div className="text-[14px] font-semibold">Reset demo workspace</div><div className="text-[13px] text-ink-2">Restore the sample files, knowledge and finance agent. Deletes everything else.</div></div>
          <button className="btn-danger" onClick={() => setReset(true)}><RotateCcw className="h-4 w-4" />Reset workspace</button>
        </section>
      )}
      <Modal open={reset} onClose={() => setReset(false)} title="Reset the demo workspace?"
        footer={<><button className="btn-ghost" onClick={() => setReset(false)}>Cancel</button><button className="btn bg-f-approval text-white" onClick={doReset} disabled={resetting}>{resetting && <Spinner />}Reset everything</button></>}>
        <p className="text-[14px]">All agents, runs, approvals, memory and uploads are deleted and the sample data is restored. You’ll sign in again with the demo account.</p>
      </Modal>
    </div>
  )
}

type Supp = { id: number; email: string; reason: string; source: string; created_by: string; created_at: string }

function DoNotContact() {
  const list = useApi<Supp[]>('/suppressions')
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const add = async () => {
    setBusy(true)
    try { const r = await api('/suppressions', { body: { emails: text, reason: 'Added manually' } }); toast.success(`Added ${r.added}${r.already_listed ? ` · ${r.already_listed} already listed` : ''}`); setText(''); list.reload() }
    catch (e: any) { toast.error(e.message) } finally { setBusy(false) }
  }
  const remove = async (s: Supp) => { try { await api(`/suppressions/${s.id}`, { method: 'DELETE' }); toast(`${s.email} can be emailed again`); list.reload() } catch (e: any) { toast.error(e.message) } }
  return (
    <section className="card p-5 mt-5">
      <h2 className="flex items-center gap-2 text-[16px] font-semibold"><Ban className="h-4 w-4" style={{ color: HEX.approval }} />Do-not-contact list</h2>
      <p className="mt-1 text-[13px] text-ink-2">No agent will ever email these people. It’s checked before drafting and again at the moment of sending. Unsubscribe replies are added automatically.</p>
      <form className="mt-3 flex gap-2" onSubmit={e => { e.preventDefault(); text.trim() && add() }}>
        <input className="input" placeholder="name@company.com, another@company.com" value={text} onChange={e => setText(e.target.value)} aria-label="Emails to add" />
        <button className="btn-primary h-10" disabled={busy || !text.trim()}>{busy ? <Spinner /> : 'Add'}</button>
      </form>
      <ul className="mt-3 divide-y divide-line rounded-lg border border-line">
        {!list.data?.length && <li className="px-3 py-3 text-[13px] text-ink-3">Nobody yet.</li>}
        {list.data?.map(s => (
          <li key={s.id} className="flex items-center gap-3 px-3 py-2">
            <span className="min-w-0 flex-1"><span className="block text-[13.5px] font-semibold truncate">{s.email}</span><span className="block text-xs text-ink-3 truncate">{s.reason} · {s.source === 'reply' ? 'from a reply' : `added by ${s.created_by}`}</span></span>
            <button className="btn-ghost btn-sm !px-2" onClick={() => remove(s)} aria-label={`Remove ${s.email}`}><X className="h-4 w-4" /></button>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Backups() {
  const b = useApi<{ backups: { name: string; size: number; created_at: string }[]; keep: number; nightly: boolean }>('/admin/backups')
  const [busy, setBusy] = useState(false)
  const now = async () => {
    setBusy(true)
    try { b.setData(await api('/admin/backups', { method: 'POST' })); toast.success('Backup saved') }
    catch (e: any) { toast.error(e.message) } finally { setBusy(false) }
  }
  return (
    <section className="card p-5 mt-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="flex-1 flex items-center gap-2 text-[16px] font-semibold"><Archive className="h-4 w-4 text-ink-2" />Backups</h2>
        <button className="btn-secondary btn-sm" disabled={busy} onClick={now}>{busy ? <Spinner /> : null}Back up now</button>
      </div>
      <p className="mt-1 text-[13px] text-ink-2">
        {b.data?.nightly ? 'A backup of the database and uploaded files is taken every night at 2 AM. ' : 'Nightly backups are off on this server. '}
        The newest {b.data?.keep ?? 14} are kept on the server. To restore one, stop the server and run <code className="text-xs bg-paper px-1 rounded">python -m app.backup restore &lt;file&gt;</code>.
      </p>
      {b.error && <div className="mt-3"><ErrorNote message={b.error} onRetry={b.reload} /></div>}
      {b.data && (b.data.backups.length
        ? <ul className="mt-3 divide-y divide-line text-[13px]">{b.data.backups.slice(0, 5).map(x => (
            <li key={x.name} className="flex items-center gap-3 py-2"><code className="flex-1 truncate text-xs">{x.name}</code>
              <span className="text-ink-3 tabular">{Math.max(1, Math.round(x.size / 1024))} KB · {dateTime(x.created_at)}</span></li>))}</ul>
        : <p className="mt-3 text-[13px] text-ink-3">No backups yet. The first nightly one runs at 2 AM, or press Back up now.</p>)}
    </section>
  )
}

type Usage = {
  plan: { id: string; label: string; agents: number | null; emails_per_month: number | null; seats: number | null; real_email: boolean }
  usage: { agents: number; emails_this_month: number; seats: number }
  plans: { id: string; label: string; agents: number | null; emails_per_month: number | null; seats: number | null; real_email: boolean; price_inr: number; price_usd: number }[]
  billing: string
}

function Meter({ label, used, limit }: { label: string; used: number; limit: number | null }) {
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0
  return (
    <div>
      <div className="flex justify-between text-[13px]"><span>{label}</span><span className="tabular text-ink-2">{used.toLocaleString('en-IN')}{limit ? ` of ${limit.toLocaleString('en-IN')}` : ' · no limit'}</span></div>
      <div className="mt-1 h-1.5 rounded-full bg-line overflow-hidden" role="progressbar" aria-label={label} aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
        <div className={`h-full rounded-full ${pct >= 100 ? 'bg-f-approval' : pct >= 80 ? 'bg-f-trigger' : 'bg-f-action'}`} style={{ width: `${limit ? pct : 0}%` }} />
      </div>
    </div>
  )
}

function PlanUsage({ admin }: { admin: boolean }) {
  const u = useApi<Usage>('/usage')
  const [busy, setBusy] = useState(false)
  const change = async (plan: string) => {
    setBusy(true)
    try { u.setData(await api('/plan', { method: 'PATCH', body: { plan } })); toast.success('Plan changed (test mode, no payment)') }
    catch (e: any) { toast.error(e.message) } finally { setBusy(false) }
  }
  if (!u.data) return u.error ? <div className="mt-5"><ErrorNote message={u.error} onRetry={u.reload} /></div> : null
  const d = u.data
  return (
    <section className="card p-5 mt-5">
      <h2 className="flex items-center gap-2 text-[16px] font-semibold"><CreditCard className="h-4 w-4 text-ink-2" />Plan and usage</h2>
      <p className="mt-1 text-[13px] text-ink-2">You’re on <b className="text-ink">{d.plan.label}</b>. Limits are checked by the server: an agent, invite or email over the limit is refused with a clear message.</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        <Meter label="Emails this month" used={d.usage.emails_this_month} limit={d.plan.emails_per_month} />
        <Meter label="Agents" used={d.usage.agents} limit={d.plan.agents} />
        <Meter label="People" used={d.usage.seats} limit={d.plan.seats} />
      </div>
      {admin && (
        <div className="mt-4 flex flex-wrap items-center gap-2">
          {d.plans.map(p => (
            <button key={p.id} disabled={busy || p.id === d.plan.id} onClick={() => change(p.id)}
              className={p.id === d.plan.id ? 'btn-primary btn-sm' : 'btn-secondary btn-sm'}>
              {p.label} · {p.price_inr ? `₹${p.price_inr.toLocaleString('en-IN')}/mo` : 'free'}
            </button>
          ))}
          {d.billing === 'test' && <span className="text-xs text-ink-3">Test mode: switching plans takes no payment until billing keys are added.</span>}
        </div>
      )}
    </section>
  )
}
