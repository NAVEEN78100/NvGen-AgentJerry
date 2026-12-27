import AxeBuilder from '@axe-core/playwright'
import { expect, test } from '@playwright/test'
import { apiToken, resetWorkspace, signIn, waitRun, watchConsole } from './helpers'

const ANALYSIS_PROMPT = 'Analyse my sales leads CSV and show me the results, then recommend related files.'

// A CSV-analysis agent: the result is a CSV preview on screen, related files that were uploaded earlier
// are recommended, and the search prompt Jerry wrote can be edited before searching.
test('analysis shows a CSV preview, recommends related files, and the search prompt is editable', async ({ page, request }) => {
  await resetWorkspace(request)
  const errors = watchConsole(page)
  await signIn(page)

  await page.getByRole('link', { name: 'Create agent' }).click()
  await page.getByLabel('Describe your task').fill(ANALYSIS_PROMPT)
  await page.getByRole('button', { name: 'Build my agent' }).click()
  await page.getByRole('button', { name: 'Run a safe test' }).click()

  // 1. the output is previewed as a CSV table, not just offered as a download
  const preview = page.getByRole('region', { name: 'Analysis result' })
  await expect(preview).toBeVisible()
  await expect(preview.getByRole('region', { name: 'Breakdown by Status table' })).toBeVisible()
  await expect(preview.getByRole('cell', { name: 'New', exact: true })).toBeVisible()
  await expect(preview.getByRole('cell', { name: '75%' })).toBeVisible()
  await preview.getByRole('tab', { name: 'Column profile' }).click()
  await expect(preview.getByRole('cell', { name: 'Email', exact: true })).toBeVisible()
  const [dl] = await Promise.all([page.waitForEvent('download'), preview.getByRole('button', { name: 'Download CSV' }).click()])
  expect(dl.suggestedFilename()).toBe('column-profile.csv')

  // 2. a separate Recommendation section lists the other uploaded files, with the reason for each
  const rec = page.getByRole('region', { name: 'Recommended files' })
  await expect(rec).toBeVisible()
  const items = rec.getByRole('listitem').filter({ hasText: /% match/ })
  await expect(items.first()).toContainText('sales_pipeline_q3.xlsx')
  await expect(items.first()).toContainText('Shares columns')
  await expect(rec.getByText('sales_leads.csv', { exact: true })).toHaveCount(0)  // never recommends the file being analysed
  await items.first().getByRole('button', { name: 'Preview' }).click()
  await expect(items.first().getByRole('region', { name: /Preview of sales_pipeline_q3.xlsx/ })).toBeVisible()

  // 3. the search prompt is editable: make it specific, search again, keep it, and reset it
  const prompt = rec.getByLabel('Search prompt')
  const suggested = await prompt.inputValue()
  expect(suggested).toContain('Files related to sales leads')
  await expect(rec.getByRole('button', { name: 'Reset to suggested' })).toBeDisabled()
  await prompt.fill('candidates interview shortlisted hiring')
  await rec.getByRole('button', { name: 'Search with this prompt' }).click()
  await expect(items.first()).toContainText('candidates.csv')
  await expect(rec.getByText(/for “candidates interview shortlisted hiring”/)).toBeVisible()
  await rec.getByRole('button', { name: 'Save for future runs' }).click()
  await expect(page.getByText('Saved — future runs will search with this prompt')).toBeVisible()

  await prompt.fill('x')  // too short to search with
  await expect(rec.getByRole('button', { name: 'Search with this prompt' })).toBeDisabled()
  await rec.getByRole('button', { name: 'Reset to suggested' }).click()
  await expect(prompt).toHaveValue(suggested)
  await expect(items.first()).toContainText('sales_pipeline_q3.xlsx')

  expect(errors).toEqual([])
})

test('a saved search prompt is used by the next run, and the analysis page passes accessibility in both themes', async ({ page, request }) => {
  test.setTimeout(120_000)
  await resetWorkspace(request)
  const h = { Authorization: `Bearer ${await apiToken(request)}` }
  const agent = await (await request.post('/api/studio', { headers: h, data: { prompt: ANALYSIS_PROMPT } })).json()
  expect(agent.requirement.pattern).toBe('analysis')
  await request.put(`/api/agents/${agent.id}/search-prompt`, { headers: h, data: { prompt: 'invoices payment due amount' } })
  const run = await waitRun(request, h, (await (await request.post(`/api/agents/${agent.id}/runs`, { headers: h, data: { mode: 'test' } })).json()).id)
  expect(run.status).toBe('completed')

  const errors = watchConsole(page)
  await signIn(page)
  await page.goto(`/agents/${agent.id}/runs/${run.id}`)
  const rec = page.getByRole('region', { name: 'Recommended files' })
  await expect(rec.getByLabel('Search prompt')).toHaveValue('invoices payment due amount')
  await expect(rec.getByRole('listitem').filter({ hasText: /% match/ }).first()).toContainText('invoices.csv')

  await page.goto(`/agents/${agent.id}`)
  await expect(page.getByText('Search prompt (edited):')).toBeVisible()
  await expect(page.getByRole('tab', { name: 'Memory' })).toHaveCount(0)
  await expect(page.getByRole('tab', { name: 'Insights' })).toHaveCount(0)

  for (const theme of ['light', 'dark']) {
    await page.evaluate(t => localStorage.setItem('agentjerry.theme', t), theme)
    await page.goto(`/agents/${agent.id}/runs/${run.id}`)
    await expect(page.getByRole('region', { name: 'Analysis result' })).toBeVisible()
    await page.waitForLoadState('networkidle')
    await page.waitForTimeout(1500)
    const { violations } = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21aa']).analyze()
    const bad = violations.filter(v => v.impact === 'serious' || v.impact === 'critical')
    expect(bad.map(v => `${theme}: ${v.id} ${v.nodes.slice(0, 3).map(n => n.target.join(' ')).join(' | ')}`)).toEqual([])
  }
  expect(errors).toEqual([])
})
