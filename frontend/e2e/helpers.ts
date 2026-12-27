import { expect, type APIRequestContext, type Page } from '@playwright/test'

export const ADMIN = 'naveen@brightpath.example'
export const PASSWORD = 'demo1234'
export const LEAD_PROMPT = 'Every Monday, check my sales spreadsheet, identify new leads, generate personalized follow-up emails, and show them to me before sending.'

export async function apiToken(request: APIRequestContext, email = ADMIN): Promise<string> {
  const r = await request.post('/api/auth/login', { data: { email, password: PASSWORD } })
  expect(r.ok()).toBeTruthy()
  return (await r.json()).token
}

/** Fresh demo workspace before a spec, so specs don't depend on each other. */
export async function resetWorkspace(request: APIRequestContext) {
  const token = await apiToken(request)
  const r = await request.post('/api/demo/reset', { headers: { Authorization: `Bearer ${token}` } })
  expect(r.ok()).toBeTruthy()
}

export async function signIn(page: Page, email = ADMIN) {
  await page.goto('/')
  await page.getByLabel('Work email').fill(email)
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('link', { name: 'Create agent' })).toBeVisible()
}

/** Build, test and deploy the lead follow-up agent through the API; start a live run that
 *  waits for approval. Returns ids for UI steps that start from there. */
export async function liveRunAwaitingApproval(request: APIRequestContext) {
  const token = await apiToken(request)
  const h = { Authorization: `Bearer ${token}` }
  const agent = await (await request.post('/api/studio', { headers: h, data: { prompt: LEAD_PROMPT } })).json()
  await waitRun(request, h, (await (await request.post(`/api/agents/${agent.id}/runs`, { headers: h, data: { mode: 'test' } })).json()).id)
  await request.post(`/api/agents/${agent.id}/deploy`, { headers: h })
  const run = await waitRun(request, h, (await (await request.post(`/api/agents/${agent.id}/runs`, { headers: h, data: { mode: 'live' } })).json()).id)
  expect(run.status).toBe('awaiting_approval')
  return { agentId: agent.id as string, runId: run.id as string, approvalId: run.approval_id as string, headers: h }
}

export async function waitRun(request: APIRequestContext, headers: Record<string, string>, runId: string) {
  for (let i = 0; i < 100; i++) {
    const run = await (await request.get(`/api/runs/${runId}`, { headers })).json()
    if (!['queued', 'running'].includes(run.status)) return run
    await new Promise(r => setTimeout(r, 200))
  }
  throw new Error(`run ${runId} did not finish`)
}

/** Fail the test on any console error or uncaught page error. */
export function watchConsole(page: Page): string[] {
  const errors: string[] = []
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', e => errors.push(String(e)))
  return errors
}
