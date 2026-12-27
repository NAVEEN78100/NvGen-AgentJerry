import { ArrowRight, CheckCircle2, KeyRound, MailCheck } from 'lucide-react'
import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Spinner } from '../components/ui'
import { api } from '../lib/api'
import { useAuth } from '../lib/auth'

/** Pages reached from emailed links. They work signed in or out. */

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen grid place-items-center bg-paper p-6">
      <div className="w-full max-w-[400px]">
        <div className="flex items-center gap-2.5 mb-8">
          <svg width="30" height="30" viewBox="0 0 32 32" aria-hidden><rect width="32" height="32" rx="9" fill="#26337A" /><path d="M11 9.5h10v2.6h-3.4v8.1c0 2.9-1.7 4.6-4.6 4.6-1 0-1.9-.2-2.6-.5l.5-2.5c.5.2 1 .3 1.6.3 1.2 0 1.8-.7 1.8-2.1v-7.9H11z" fill="#fff" /><circle cx="23" cy="21.5" r="2.3" fill="#F5B83D" /></svg>
          <span className="font-display text-[19px] font-semibold">NvGen-AgentJerry</span>
        </div>
        <div className="card p-6">{children}</div>
      </div>
    </div>
  )
}

function LinkProblem({ message }: { message: string }) {
  return (
    <>
      <h1 className="text-[22px] font-semibold">This link doesn’t work</h1>
      <p className="mt-2 text-[14px] text-ink-2">{message}</p>
      <Link to="/" className="btn-secondary mt-5 w-full">Go to sign in</Link>
    </>
  )
}

function PasswordField({ value, onChange, id = 'pw' }: { value: string; onChange: (v: string) => void; id?: string }) {
  return (
    <div>
      <label className="label" htmlFor={id}>Choose a password</label>
      <input id={id} type="password" className="input" autoComplete="new-password" value={value} onChange={e => onChange(e.target.value)} required minLength={10} />
      <p className="mt-1 text-xs text-ink-3">At least 10 characters. Avoid common passwords like “password123”.</p>
    </div>
  )
}

export function AcceptInvite() {
  const { token } = useParams()
  const nav = useNavigate()
  const { signInWithToken } = useAuth()
  const [info, setInfo] = useState<{ email: string; name: string; org: string } | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api(`/auth/invite/${token}`).then(d => { setInfo(d); setName(d.name) }).catch(e => setProblem(e.message))
  }, [token])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setError(null)
    try {
      const r = await api(`/auth/invite/${token}`, { body: { name, password } })
      await signInWithToken(r.token)
      nav('/', { replace: true })
    } catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }

  return (
    <AuthShell>
      {problem ? <LinkProblem message={problem} /> : !info ? <div className="py-8 grid place-items-center"><Spinner className="h-5 w-5 text-ink-3" /></div> : (
        <form onSubmit={submit}>
          <MailCheck className="h-7 w-7 text-brand" />
          <h1 className="mt-3 text-[22px] font-semibold">Join {info.org}</h1>
          <p className="mt-1 text-[14px] text-ink-2">You’ll sign in as <b className="text-ink">{info.email}</b>.</p>
          <div className="mt-5 space-y-4">
            <div><label className="label" htmlFor="name">Your name</label><input id="name" className="input" value={name} onChange={e => setName(e.target.value)} required minLength={2} autoComplete="name" /></div>
            <PasswordField value={password} onChange={setPassword} />
            {error && <p role="alert" className="text-[13px] text-f-approval">{error}</p>}
            <button className="btn-primary btn-lg w-full" disabled={busy}>{busy ? <Spinner /> : <>Join and sign in <ArrowRight className="h-4 w-4" /></>}</button>
          </div>
        </form>
      )}
    </AuthShell>
  )
}

export function ResetPassword() {
  const { token } = useParams()
  const [email, setEmail] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState(false)

  useEffect(() => { api(`/auth/reset/${token}`).then(d => setEmail(d.email)).catch(e => setProblem(e.message)) }, [token])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    setBusy(true); setError(null)
    try { await api(`/auth/reset/${token}`, { body: { password } }); setDone(true) }
    catch (err: any) { setError(err.message) } finally { setBusy(false) }
  }

  return (
    <AuthShell>
      {problem ? <LinkProblem message={problem} /> : done ? (
        <>
          <CheckCircle2 className="h-7 w-7 text-f-action" />
          <h1 className="mt-3 text-[22px] font-semibold">Password changed</h1>
          <p className="mt-1 text-[14px] text-ink-2">Sign in with your new password.</p>
          <Link to="/" className="btn-primary mt-5 w-full">Go to sign in</Link>
        </>
      ) : !email ? <div className="py-8 grid place-items-center"><Spinner className="h-5 w-5 text-ink-3" /></div> : (
        <form onSubmit={submit}>
          <KeyRound className="h-7 w-7 text-brand" />
          <h1 className="mt-3 text-[22px] font-semibold">Set a new password</h1>
          <p className="mt-1 text-[14px] text-ink-2">For <b className="text-ink">{email}</b>. This link works once.</p>
          <div className="mt-5 space-y-4">
            <PasswordField value={password} onChange={setPassword} />
            {error && <p role="alert" className="text-[13px] text-f-approval">{error}</p>}
            <button className="btn-primary btn-lg w-full" disabled={busy}>{busy ? <Spinner /> : 'Save new password'}</button>
          </div>
        </form>
      )}
    </AuthShell>
  )
}
