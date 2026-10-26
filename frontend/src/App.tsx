import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Layout } from './components/Layout'
import { Spinner } from './components/ui'
import { useAuth } from './lib/auth'
import { Login } from './pages/Login'

// each screen is downloaded the first time it's opened, so the first load stays small
const AcceptInvite = lazy(() => import('./pages/AccountLinks').then(m => ({ default: m.AcceptInvite })))
const ResetPassword = lazy(() => import('./pages/AccountLinks').then(m => ({ default: m.ResetPassword })))
const Activity = lazy(() => import('./pages/Activity').then(m => ({ default: m.Activity })))
const AgentDetail = lazy(() => import('./pages/AgentDetail').then(m => ({ default: m.AgentDetail })))
const Agents = lazy(() => import('./pages/Agents').then(m => ({ default: m.Agents })))
const ApprovalReview = lazy(() => import('./pages/ApprovalReview').then(m => ({ default: m.ApprovalReview })))
const Approvals = lazy(() => import('./pages/Approvals').then(m => ({ default: m.Approvals })))
const DataFiles = lazy(() => import('./pages/DataFiles').then(m => ({ default: m.DataFiles })))
const Home = lazy(() => import('./pages/Home').then(m => ({ default: m.Home })))
const Knowledge = lazy(() => import('./pages/Knowledge').then(m => ({ default: m.Knowledge })))
const Outbox = lazy(() => import('./pages/Outbox').then(m => ({ default: m.Outbox })))
const Replies = lazy(() => import('./pages/Replies').then(m => ({ default: m.Replies })))
const Team = lazy(() => import('./pages/Team').then(m => ({ default: m.Team })))
const Insights = lazy(() => import('./pages/Insights').then(m => ({ default: m.Insights })))
const Quality = lazy(() => import('./pages/Quality').then(m => ({ default: m.Quality })))
const RunView = lazy(() => import('./pages/RunView').then(m => ({ default: m.RunView })))
const Runs = lazy(() => import('./pages/Runs').then(m => ({ default: m.Runs })))
const SettingsPage = lazy(() => import('./pages/Settings').then(m => ({ default: m.SettingsPage })))
const Studio = lazy(() => import('./pages/Studio').then(m => ({ default: m.Studio })))
const SwipeReview = lazy(() => import('./pages/SwipeReview').then(m => ({ default: m.SwipeReview })))

export default function App() {
  const { user, loading } = useAuth()
  if (loading) return <div className="min-h-screen grid place-items-center"><Spinner className="h-6 w-6 text-ink-3" /></div>
  const linkRoutes = [
    <Route key="invite" path="/invite/:token" element={<AcceptInvite />} />,
    <Route key="reset" path="/reset/:token" element={<ResetPassword />} />,
  ]
  if (!user) return <Suspense fallback={<PageSpinner />}><Routes>{linkRoutes}<Route path="*" element={<Login />} /></Routes></Suspense>
  return (
    <Suspense fallback={<PageSpinner />}>
    <Routes>
      <Route path="/login" element={<Navigate to="/" replace />} />
      {linkRoutes}
      <Route path="approvals/:approvalId/swipe" element={<SwipeReview />} />
      <Route element={<Layout />}>
        <Route index element={<Home />} />
        <Route path="studio" element={<Studio />} />
        <Route path="studio/:agentId" element={<Studio />} />
        <Route path="agents" element={<Agents />} />
        <Route path="agents/:agentId" element={<AgentDetail />} />
        <Route path="agents/:agentId/runs/:runId" element={<RunView />} />
        <Route path="runs" element={<Runs />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="approvals/:approvalId" element={<ApprovalReview />} />
        <Route path="data" element={<DataFiles />} />
        <Route path="knowledge" element={<Knowledge />} />
        <Route path="outbox" element={<Outbox />} />
        <Route path="replies" element={<Replies />} />
        <Route path="team" element={<Team />} />
        <Route path="insights" element={<Insights />} />
        <Route path="quality" element={<Quality />} />
        <Route path="activity" element={<Activity />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
    </Suspense>
  )
}

function PageSpinner() {
  return <div className="min-h-[60vh] grid place-items-center"><Spinner className="h-6 w-6 text-ink-3" /></div>
}
