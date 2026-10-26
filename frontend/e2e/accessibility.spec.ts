import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { liveRunAwaitingApproval, resetWorkspace, signIn } from './helpers'

// axe-core scan of every screen; serious and critical issues fail the build.
const PAGES = ['/', '/studio', '/agents', '/approvals', '/replies', '/runs', '/insights', '/data', '/knowledge',
  '/outbox', '/team', '/activity', '/quality', '/settings']

async function scan(page: import('@playwright/test').Page, where: string) {
  await page.waitForLoadState('networkidle')
  await page.waitForTimeout(1500) // let entrance animations (fades up to ~1.2 s) finish before measuring contrast
  const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze()
  const bad = violations.filter(v => v.impact === 'serious' || v.impact === 'critical')
  const report = bad.map(v => `${where}: ${v.id} (${v.impact}) ${v.help} -> ${v.nodes.slice(0, 3).map(n => n.target.join(' ')).join(' | ')}`)
  expect(report, report.join('\n')).toEqual([])
}

test('sign-in page has no serious accessibility issues', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
  await scan(page, '/ (signed out)')
})

test('every signed-in page has no serious accessibility issues', async ({ page, request }) => {
  test.setTimeout(180_000)  // ~20 screens, each scanned after animations settle
  await resetWorkspace(request)
  const live = await liveRunAwaitingApproval(request)
  await signIn(page)
  for (const path of [...PAGES, `/approvals/${live.approvalId}`, `/agents/${live.agentId}`,
    `/agents/${live.agentId}/runs/${live.runId}`]) {
    await page.goto(path)
    await scan(page, path)
  }
})

test('every screen also passes in dark mode', async ({ page, request }) => {
  test.setTimeout(180_000)
  await resetWorkspace(request)
  const live = await liveRunAwaitingApproval(request)
  await page.addInitScript(() => localStorage.setItem('agentjerry.theme', 'dark'))
  await page.goto('/')
  await expect(page.locator('html')).toHaveClass(/dark/)
  await scan(page, '/ (signed out, dark)')
  await signIn(page)
  for (const path of [...PAGES, `/approvals/${live.approvalId}`, `/agents/${live.agentId}`,
    `/agents/${live.agentId}/runs/${live.runId}`, `/approvals/${live.approvalId}/swipe`]) {
    await page.goto(path)
    await scan(page, `${path} (dark)`)
  }
})
