import { BellRing, Copy, KeyRound, Laptop, Mail, UserPlus, Users } from 'lucide-react'
import { useState } from 'react'
import { toast } from 'sonner'
import { ErrorNote, Modal, PageHeader, Skeleton, Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import { timeAgo } from '../lib/format'
import { useApi } from '../lib/hooks'

type Member = {
  id: string; name: string; email: string; role: string; title: string; agents_built: number; approves_for: string[]
  approvals_decided: number; approvals_pending: number; joined_at: string; is_me: boolean; active: boolean; invited: boolean
}

function Avatar({ name, dim }: { name: string; dim?: boolean }) {
  return <span className={`h-10 w-10 rounded-full text-white grid place-items-center text-sm font-bold shrink-0 ${dim ? 'bg-ink-3' : 'bg-brand'}`}>{name.split(' ').map(s => s[0]).slice(0, 2).join('').toUpperCase()}</span>
}

export function Team() {
  const { user } = useAuth()
  const admin = user?.role === 'admin'
  const team = useApi<Member[]>('/team')
  const [inviting, setInviting] = useState(false)
  const [form, setForm] = useState({ name: '', email: '', title: '', role: 'member' })
  const [sent, setSent] = useState<{ name: string; email: string; emailed: boolean; invite_link?: string } | null>(null)
  const [confirm, setConfirm] = useState<Member | null>(null)
  const [busy, setBusy] = useState(false)
  const [pw, setPw] = useState({ current: '', new: '' })
  const prefs = useApi<{ email_digest: boolean; email_on: boolean; preview: { pending: number; interested: number; failed: number } }>('/me/prefs')
  const setDigest = async (on: boolean) => {
    try { prefs.setData(await api('/me/prefs', { method: 'PATCH', body: { email_digest: on } })); toast.success(on ? 'You’ll get a summary at 9 AM on days with something to report' : 'Daily summary turned off') }
    catch (e: any) { toast.error(e.message) }
  }
  const sendDigest = async () => {
    try { const r = await api<{ to: string }>('/me/digest/send', { method: 'POST' }); toast.success(`Summary sent to ${r.to}`) }
    catch (e: any) { toast.error(e.message) }
  }
  const devices = useApi<{ id: string; device: string; ip: string; signed_in_at: string; last_used_at: string; current: boolean }[]>('/auth/sessions')
  const endDevice = async (id: string) => {
    try { await api(`/auth/sessions/${id}`, { method: 'DELETE' }); toast.success('Signed out that device'); devices.reload() }
    catch (e: any) { toast.error(e.message) }
  }
  const endOthers = async () => {
    try { const r = await api<{ ended: number }>('/auth/sessions/sign-out-others', { method: 'POST' }); toast.success(r.ended ? `Signed out ${r.ended} other device${r.ended === 1 ? '' : 's'}` : 'No other devices were signed in'); devices.reload() }
    catch (e: any) { toast.error(e.message) }
  }

  const invite = async () => {
    setBusy(true)
    try { const r = await api('/team/invite', { body: form }); setSent(r); setInviting(false); setForm({ name: '', email: '', title: '', role: 'member' }); team.reload() }
    catch (e: any) { toast.error(e.message) } finally { setBusy(false) }
  }
  const setRole = async (m: Member, role: string) => {
    try { await api(`/team/${m.id}`, { method: 'PATCH', body: { role } }); toast.success(`${m.name} is now ${role === 'admin' ? 'an admin' : 'a member'}`); team.reload() }
    catch (e: any) { toast.error(e.message); team.reload() }
  }
  const setActive = async (m: Member, active: boolean) => {
    setBusy(true)
    try {
      const r = await api(`/team/${m.id}/${active ? 'activate' : 'deactivate'}`, { method: 'POST' })
      toast.success(active ? `${m.name} can sign in again` : `${m.name} was deactivated${r.approvals_moved ? `; ${r.approvals_moved} approval${r.approvals_moved === 1 ? '' : 's'} moved to you` : ''}`)
      setConfirm(null); team.reload()
    } catch (e: any) { toast.error(e.message) } finally { setBusy(false) }
  }
  const changePw = async () => {
    setBusy(true)
    try { await api('/auth/password', { body: pw }); toast.success('Password changed'); setPw({ current: '', new: '' }) }
    catch (e: any) { toast.error(e.message) } finally { setBusy(false) }
  }

  return (
    <div className="max-w-[960px]">
      <PageHeader title="Team" subtitle="Who builds agents and who approves what they send. Assign an approver on any agent; turn on the four-eyes rule in Settings to require a second person."
        actions={admin && <button className="btn-primary" onClick={() => setInviting(true)}><UserPlus className="h-4 w-4" />Invite someone</button>} />
      {team.error && <ErrorNote message={team.error} onRetry={team.reload} />}
      {!team.data && !team.error && <Skeleton className="h-64" />}
      <div className="card divide-y divide-line">
        {team.data?.map(m => (
          <div key={m.id} className={`flex flex-wrap items-center gap-4 p-4 ${m.active ? '' : 'bg-paper/70'}`}>
            <Avatar name={m.name} dim={!m.active || m.invited} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className={`text-[14.5px] font-semibold ${m.active ? '' : 'text-ink-3'}`}>{m.name}</span>
                {m.is_me && <span className="text-2xs font-semibold text-ink-3">You</span>}
                {m.invited && m.active && <span className="text-2xs font-semibold text-f-trigger bg-f-triggerbg h-5 px-1.5 rounded inline-flex items-center">Invited, not joined yet</span>}
                {!m.active && <span className="text-2xs font-semibold text-ink-2 bg-line h-5 px-1.5 rounded inline-flex items-center">Deactivated</span>}
              </div>
              <div className="text-xs text-ink-2">{m.title || '—'} · {m.email} · {m.invited ? 'invited' : 'joined'} {timeAgo(m.joined_at)}</div>
              {!!m.approves_for.length && <div className="mt-1 text-xs text-ink-2">Approves: <span className="text-ink">{m.approves_for.join(', ')}</span></div>}
            </div>
            <div className="flex gap-5 text-center text-xs text-ink-3">
              <div><div className="font-display text-[18px] font-semibold text-ink tabular">{m.agents_built}</div>agents built</div>
              <div><div className="font-display text-[18px] font-semibold text-ink tabular">{m.approvals_decided}</div>decisions</div>
              <div><div className={`font-display text-[18px] font-semibold tabular ${m.approvals_pending ? 'text-f-approval' : 'text-ink'}`}>{m.approvals_pending}</div>waiting</div>
            </div>
            {admin ? (
              <div className="flex items-center gap-2">
                <select aria-label={`Role for ${m.name}`} className="input h-9 w-[120px]" value={m.role} disabled={!m.active} onChange={e => setRole(m, e.target.value)}>
                  <option value="admin">Admin</option><option value="member">Member</option>
                </select>
                {!m.is_me && (m.active
                  ? <button className="btn-ghost btn-sm" onClick={() => setConfirm(m)}>Deactivate</button>
                  : <button className="btn-secondary btn-sm" disabled={busy} onClick={() => setActive(m, true)}>Turn back on</button>)}
              </div>
            ) : <span className="text-xs font-semibold text-ink-2 w-[120px] text-right">{m.role === 'admin' ? 'Admin' : 'Member'}</span>}
          </div>
        ))}
      </div>
      <p className="mt-3 text-xs text-ink-3"><b>Admins</b> change safety policy, email delivery and the team, and can approve anything. <b>Members</b> build agents and approve what’s assigned to them. Deactivated people keep their history but can’t sign in.</p>

      <section className="card p-5 mt-6 max-w-[520px]">
        <h2 className="flex items-center gap-2 text-[15px] font-semibold"><KeyRound className="h-4 w-4 text-ink-2" />Change your password</h2>
        <form className="mt-3 grid gap-3" onSubmit={e => { e.preventDefault(); changePw() }}>
          <div><label className="label" htmlFor="cur">Current password</label><input id="cur" type="password" className="input" value={pw.current} onChange={e => setPw(p => ({ ...p, current: e.target.value }))} required autoComplete="current-password" /></div>
          <div><label className="label" htmlFor="new">New password</label><input id="new" type="password" className="input" minLength={10} value={pw.new} onChange={e => setPw(p => ({ ...p, new: e.target.value }))} required autoComplete="new-password" /><p className="mt-1 text-xs text-ink-3">At least 10 characters, and not a common password.</p></div>
          <div><button className="btn-secondary" disabled={busy || pw.new.length < 10}>Change password</button></div>
        </form>
      </section>

      {prefs.data && (
        <section className="card p-5 mt-6 max-w-[720px]">
          <div className="flex items-start gap-3">
            <button role="switch" aria-checked={prefs.data.email_digest} aria-label="Daily summary email" onClick={() => setDigest(!prefs.data!.email_digest)}
              className={`relative mt-0.5 h-6 w-11 rounded-full transition-colors shrink-0 ${prefs.data.email_digest ? 'bg-f-action' : 'bg-line-strong'}`}>
              <span className={`absolute top-0.5 left-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform ${prefs.data.email_digest ? 'translate-x-5' : ''}`} />
            </button>
            <div className="flex-1">
              <h2 className="flex items-center gap-2 text-[15px] font-semibold"><BellRing className="h-4 w-4 text-ink-2" />Daily summary email</h2>
              <p className="mt-0.5 text-[13px] text-ink-2">At 9 AM: approvals waiting for you, interested replies and failed runs from the last day. Skipped on days with nothing to report.
                {' '}Right now: <b>{prefs.data.preview.pending}</b> waiting, <b>{prefs.data.preview.interested}</b> interested, <b>{prefs.data.preview.failed}</b> failed.</p>
              {!prefs.data.email_on && <p className="mt-1 text-xs text-f-trigger">Email delivery is in sandbox mode, so summaries aren’t sent until an admin turns on SMTP in Settings.</p>}
            </div>
            {prefs.data.email_on && <button className="btn-secondary btn-sm" onClick={sendDigest}>Send me one now</button>}
          </div>
        </section>
      )}

      <section className="card p-5 mt-6 max-w-[720px]">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="flex-1 flex items-center gap-2 text-[15px] font-semibold"><Laptop className="h-4 w-4 text-ink-2" />Your signed-in devices</h2>
          {(devices.data?.length || 0) > 1 && <button className="btn-secondary btn-sm" onClick={endOthers}>Sign out everywhere else</button>}
        </div>
        {devices.error && <div className="mt-3"><ErrorNote message={devices.error} onRetry={devices.reload} /></div>}
        <ul className="mt-3 divide-y divide-line">
          {devices.data?.map(d => (
            <li key={d.id} className="flex items-center gap-3 py-2.5 text-[13.5px]">
              <span className="flex-1 min-w-0">
                <span className="font-semibold">{d.device}</span>{d.current && <span className="ml-2 text-2xs font-semibold text-f-action">This device</span>}
                <span className="block text-xs text-ink-3">Signed in {timeAgo(d.signed_in_at)} · last active {timeAgo(d.last_used_at)}{d.ip ? ` · ${d.ip}` : ''}</span>
              </span>
              {!d.current && <button className="btn-ghost btn-sm" onClick={() => endDevice(d.id)}>Sign out</button>}
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-ink-3">You stay signed in on a device for up to 30 days of inactivity. Resetting your password signs out every device.</p>
      </section>

      <Modal open={inviting} onClose={() => setInviting(false)} title="Invite someone"
        footer={<><button className="btn-ghost" onClick={() => setInviting(false)}>Cancel</button><button className="btn-primary" onClick={invite} disabled={busy || !form.email}>{busy && <Spinner />}Send invite</button></>}>
        <div className="grid gap-3">
          {([['email', 'Work email', 'divya@brightpath.example'], ['name', 'Name (optional)', 'Divya Nair'], ['title', 'Job title (optional)', 'Sales Executive']] as const).map(([k, l, ph]) => (
            <div key={k}><label className="label" htmlFor={k}>{l}</label><input id={k} className="input" placeholder={ph} value={form[k]} onChange={e => setForm(f => ({ ...f, [k]: e.target.value }))} /></div>
          ))}
          <div><label className="label" htmlFor="role">Role</label><select id="role" className="input" value={form.role} onChange={e => setForm(f => ({ ...f, role: e.target.value }))}><option value="member">Member</option><option value="admin">Admin</option></select></div>
          <p className="text-xs text-ink-3">They get a link to set their own password. It works once, for 7 days.</p>
        </div>
      </Modal>

      <Modal open={!!sent} onClose={() => setSent(null)} title={sent?.emailed ? `Invite sent to ${sent?.email}` : `Invite ready for ${sent?.name}`} footer={<button className="btn-primary" onClick={() => setSent(null)}>Done</button>}>
        {sent?.emailed ? (
          <p className="flex items-start gap-2 text-[14px]"><Mail className="h-4 w-4 mt-0.5 text-f-action shrink-0" />They’ll get an email with a link to set their password and join.</p>
        ) : (
          <>
            <p className="text-[14px]">Email delivery is in sandbox mode, so nothing was emailed. Send them this link yourself. It works once, for 7 days.</p>
            <div className="mt-3 flex items-center gap-2 rounded-lg bg-paper border border-line p-3">
              <code className="flex-1 min-w-0 truncate text-xs">{sent?.invite_link}</code>
              <button className="btn-ghost btn-sm !px-2" aria-label="Copy invite link" onClick={() => { navigator.clipboard?.writeText(sent?.invite_link || ''); toast('Copied') }}><Copy className="h-3.5 w-3.5" /></button>
            </div>
          </>
        )}
      </Modal>

      <Modal open={!!confirm} onClose={() => setConfirm(null)} title={`Deactivate ${confirm?.name}?`}
        footer={<><button className="btn-ghost" onClick={() => setConfirm(null)}>Cancel</button><button className="btn-danger" disabled={busy} onClick={() => confirm && setActive(confirm, false)}>{busy && <Spinner />}Deactivate</button></>}>
        <p className="text-[14px]">They’re signed out right away and can’t sign in. Their agents, runs and decisions stay in the history.
          {confirm?.approvals_pending ? <> Their <b>{confirm.approvals_pending} waiting approval{confirm.approvals_pending === 1 ? '' : 's'}</b> move to you.</> : null} You can turn them back on later.</p>
      </Modal>
      {team.data && team.data.length === 1 && <div className="mt-4 text-[13px] text-ink-2 flex items-center gap-2"><Users className="h-4 w-4" />Invite a colleague to route approvals to them.</div>}
    </div>
  )
}
