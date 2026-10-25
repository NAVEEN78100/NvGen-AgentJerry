import { AnimatePresence, motion } from 'framer-motion'
import { ArrowRight } from 'lucide-react'
import { useEffect, useState, type FormEvent } from 'react'
import { Navigate } from 'react-router-dom'
import { AnnotatedText, FieldSwatch } from '../components/Annotated'
import { Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'
import type { FieldKey, Span } from '../lib/types'

function spansFor(text: string, marks: [string, FieldKey, string][]): Span[] {
  return marks.map(([t, field, label]) => {
    const start = text.indexOf(t)
    return { start, end: start + t.length, text: t, field, label }
  })
}

const EXAMPLES = [
  {
    text: 'Every Monday, read my sales spreadsheet, find new leads, draft follow-up emails and show them to me first.',
    marks: [['Every Monday', 'trigger', 'When'], ['my sales spreadsheet', 'data', 'Data'], ['new leads', 'audience', 'Who'],
      ['draft follow-up emails', 'action', 'Does'], ['show them to me first', 'approval', 'Safety']] as [string, FieldKey, string][],
  },
  {
    text: 'Every weekday at 10am, check the invoices sheet for overdue invoices and send a polite reminder after I approve.',
    marks: [['Every weekday', 'trigger', 'When'], ['at 10am', 'trigger', 'When'], ['the invoices sheet', 'data', 'Data'],
      ['overdue invoices', 'audience', 'Who'], ['send a polite reminder', 'action', 'Does'], ['after I approve', 'approval', 'Safety']] as [string, FieldKey, string][],
  },
  {
    text: 'Find shortlisted candidates in the candidates spreadsheet and draft interview invitations for me to review.',
    marks: [['shortlisted candidates', 'audience', 'Who'], ['the candidates spreadsheet', 'data', 'Data'],
      ['draft interview invitations', 'action', 'Does'], ['for me to review', 'approval', 'Safety']] as [string, FieldKey, string][],
  },
]

export function Login() {
  const { user, login, signInWithToken } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [pub, setPub] = useState<{ workspace: string | null; demo_accounts: { email: string; label: string }[]; demo_password?: string | null; needs_setup?: boolean } | null>(null)
  const [setup, setSetup] = useState({ company: '', name: '' })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [ex, setEx] = useState(0)
  const [forgot, setForgot] = useState(false)
  const [sentMsg, setSentMsg] = useState<string | null>(null)

  useEffect(() => {
    api<NonNullable<typeof pub>>('/public/config').then(c => {
      setPub(c)
      if (c.demo_accounts.length && c.demo_password) { setEmail(e => e || c.demo_accounts[0].email); setPassword(p => p || c.demo_password!) }
    }).catch(() => setPub({ workspace: null, demo_accounts: [] }))
  }, [])

  useEffect(() => {
    const t = window.setInterval(() => setEx(e => (e + 1) % EXAMPLES.length), 5200)
    return () => clearInterval(t)
  }, [])

  if (user) return <Navigate to="/" replace />

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setError(null)
    try {
      if (pub?.needs_setup) await signInWithToken((await api<{ token: string }>('/setup', { body: { ...setup, email, password } })).token)
      else if (forgot) setSentMsg((await api<{ message: string }>('/auth/forgot', { body: { email } })).message)
      else await login(email, password)
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }
  const cur = EXAMPLES[ex]
  const legend = Array.from(new Map(cur.marks.map(m => [m[1], m[2]])).entries())

  return (
    <div className="min-h-screen grid lg:grid-cols-[1.15fr_1fr] bg-surface">
      <section className="relative hidden lg:flex flex-col justify-between p-12 bg-paper border-r border-line overflow-hidden">
        <div className="flex items-center gap-2.5">
          <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="9" fill="#26337A" /><path d="M11 9.5h10v2.6h-3.4v8.1c0 2.9-1.7 4.6-4.6 4.6-1 0-1.9-.2-2.6-.5l.5-2.5c.5.2 1 .3 1.6.3 1.2 0 1.8-.7 1.8-2.1v-7.9H11z" fill="#fff" /><circle cx="23" cy="21.5" r="2.3" fill="#F5B83D" /></svg>
          <span className="font-display text-[19px] font-semibold">NvGen-AgentJerry</span>
        </div>
        <div className="max-w-[560px]">
          <h1 className="font-display text-[44px] leading-[1.05] font-semibold tracking-tight">
            Say what you do every week.<br />Jerry turns it into an agent.
          </h1>
          <p className="mt-4 text-ink-2 text-[16px] max-w-[48ch]">
            No triggers, APIs or flowcharts. Describe the job in your own words, test it safely, and approve anything that leaves the building.
          </p>
          <div className="mt-10 card p-6 min-h-[188px]">
            <AnimatePresence mode="wait">
              <motion.div key={ex} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.3 }}>
                <AnnotatedText text={cur.text} spans={spansFor(cur.text, cur.marks)} size="lg" />
                <div className="mt-4 flex flex-wrap gap-x-4 gap-y-1.5">
                  {legend.map(([f, l], i) => (
                    <motion.span key={f} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: 0.7 + i * 0.08 }}
                      className="inline-flex items-center gap-1.5 text-xs font-semibold text-ink-2"><FieldSwatch field={f} />{l}</motion.span>
                  ))}
                </div>
              </motion.div>
            </AnimatePresence>
          </div>
        </div>
        <p className="text-xs text-ink-3">Every sensitive action waits for a person. Every run is logged.</p>
      </section>

      <section className="flex items-center justify-center p-6 sm:p-12">
        <form onSubmit={submit} className="w-full max-w-[380px]">
          <div className="lg:hidden flex items-center gap-2.5 mb-10">
            <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="9" fill="#26337A" /><path d="M11 9.5h10v2.6h-3.4v8.1c0 2.9-1.7 4.6-4.6 4.6-1 0-1.9-.2-2.6-.5l.5-2.5c.5.2 1 .3 1.6.3 1.2 0 1.8-.7 1.8-2.1v-7.9H11z" fill="#fff" /><circle cx="23" cy="21.5" r="2.3" fill="#F5B83D" /></svg>
            <span className="font-display text-[19px] font-semibold">NvGen-AgentJerry</span>
          </div>
          <h2 className="text-[26px] font-semibold">{pub?.needs_setup ? 'Create your workspace' : forgot ? 'Reset your password' : 'Sign in'}</h2>
          <p className="mt-1 text-ink-2">{pub?.needs_setup ? 'This server is new. Set up your company and your admin account.' : forgot ? 'We’ll email you a link to choose a new one.' : (pub?.workspace ? `to the ${pub.workspace} workspace.` : 'to your workspace.')}</p>
          <div className="mt-8 space-y-4">
            {pub?.needs_setup && (<>
              <div><label className="label" htmlFor="company">Company name</label><input id="company" className="input" value={setup.company} onChange={e => setSetup(s => ({ ...s, company: e.target.value }))} required minLength={2} autoComplete="organization" /></div>
              <div><label className="label" htmlFor="fullname">Your name</label><input id="fullname" className="input" value={setup.name} onChange={e => setSetup(s => ({ ...s, name: e.target.value }))} required minLength={2} autoComplete="name" /></div>
            </>)}
            <div>
              <label className="label" htmlFor="email">Work email</label>
              <input id="email" className="input" type="email" autoComplete="email" value={email} onChange={e => setEmail(e.target.value)} required />
            </div>
            {!forgot && (
              <div>
                <div className="flex items-baseline justify-between"><label className="label" htmlFor="pw">{pub?.needs_setup ? 'Choose a password' : 'Password'}</label>
                  {!pub?.needs_setup && <button type="button" className="text-xs font-semibold text-brand hover:underline" onClick={() => { setForgot(true); setError(null); setSentMsg(null) }}>Forgot password?</button>}</div>
                <input id="pw" className="input" type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required />
              </div>
            )}
            {error && <p role="alert" className="text-[13px] text-f-approval">{error}</p>}
            {sentMsg && <p role="status" className="rounded-lg bg-f-actionbg/70 px-3 py-2 text-[13px]">{sentMsg}</p>}
            <button className="btn-primary btn-lg w-full" disabled={busy}>{busy ? <Spinner /> : pub?.needs_setup ? <>Create workspace <ArrowRight className="h-4 w-4" /></> : forgot ? 'Email me a reset link' : <>Sign in <ArrowRight className="h-4 w-4" /></>}</button>
            {forgot && <button type="button" className="w-full text-[13px] font-semibold text-ink-2 hover:text-ink" onClick={() => { setForgot(false); setSentMsg(null); setError(null) }}>Back to sign in</button>}
          </div>
          {!!pub?.demo_accounts.length && (
            <div className="mt-8 rounded-xl bg-paper border border-line p-4 text-[12.5px] text-ink-2">
              <div className="font-semibold text-ink mb-1">Demo accounts</div>
              {pub.demo_accounts.map(a => (
                <button key={a.email} type="button" className="block hover:text-ink" onClick={() => { setEmail(a.email); if (pub.demo_password) setPassword(pub.demo_password) }}>{a.email} — {a.label}</button>
              ))}
              {pub.demo_password && <div className="mt-1 text-ink-3">Password: {pub.demo_password}</div>}
            </div>
          )}
        </form>
      </section>
    </div>
  )
}
