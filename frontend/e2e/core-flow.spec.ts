import { expect, test } from '@playwright/test'
import { LEAD_PROMPT, resetWorkspace, signIn, watchConsole } from './helpers'

// The design document's Section 11 scenario, through the real screens:
// 20 leads -> 15 new -> safe test sends nothing -> go live -> approve 12 / reject 3 with the
// keyboard -> 12 sent -> the next run skips those 12 and offers only the 3 rejected again.
test('describe, test, go live, approve with the keyboard, send, and the next run skips who was emailed', async ({ page, request }) => {
  await resetWorkspace(request)
  const errors = watchConsole(page)
  await signIn(page)

  await page.getByRole('link', { name: 'Create agent' }).click()
  await page.getByLabel('Describe your task').fill(LEAD_PROMPT)
  await page.getByRole('button', { name: 'Build my agent' }).click()
  await page.getByRole('button', { name: 'Run a safe test' }).click()

  // safe test: real data, nothing sent
  await expect(page.getByText('Loaded 20 leads from sales_leads.csv.')).toBeVisible()
  await expect(page.getByText(/15 of 20 leads match/)).toBeVisible()
  await expect(page.getByText(/Test mode — 15 emails were not sent/)).toBeVisible()
  await page.getByRole('button', { name: /Go live/ }).click()
  await expect(page.getByRole('button', { name: 'Run now' })).toBeVisible()

  await page.getByRole('button', { name: 'Run now' }).click()
  await page.getByRole('link', { name: /Review drafts/ }).click()
  await expect(page.getByRole('listbox', { name: 'Drafts' }).getByRole('option')).toHaveCount(15)

  // keyboard review: A approves and moves on, R rejects
  for (let i = 0; i < 12; i++) await page.keyboard.press('a')
  for (let i = 0; i < 3; i++) await page.keyboard.press('r')
  await expect(page.getByText('12 approved', { exact: true }).first()).toBeVisible()
  await expect(page.getByText('3 rejected', { exact: true }).first()).toBeVisible()
  await page.getByRole('button', { name: 'Send 12 approved' }).click()
  await expect(page.getByText(/Sent 12 emails\. 3 rejected/)).toBeVisible()

  await page.goto('/outbox')
  await expect(page.locator('li', { hasText: /follow/i })).toHaveCount(12)

  // memory: the second run skips the 12 and offers only the 3 rejected
  await page.goto('/agents')
  await page.getByRole('link', { name: /Monday new lead follow-ups/ }).first().click()
  await page.getByRole('button', { name: 'Run now' }).click()
  await page.getByRole('link', { name: /Review drafts/ }).click()
  await expect(page.getByRole('listbox', { name: 'Drafts' }).getByRole('option')).toHaveCount(3)

  expect(errors).toEqual([])
})
