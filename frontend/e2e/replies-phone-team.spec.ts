import { expect, test } from '@playwright/test'
import { liveRunAwaitingApproval, resetWorkspace, signIn, waitRun, watchConsole } from './helpers'

async function approveAll(request: import('@playwright/test').APIRequestContext) {
  const live = await liveRunAwaitingApproval(request)
  const ap = await (await request.get(`/api/approvals/${live.approvalId}`, { headers: live.headers })).json()
  await request.post(`/api/approvals/${live.approvalId}/decide`, {
    headers: live.headers, data: { decisions: ap.items.map((it: { id: number }) => ({ id: it.id, status: 'approved' })) },
  })
  return live
}

test('replies: an unsubscribe goes to do-not-contact; an interested reply gets a dated suggestion you can send', async ({ page, request }) => {
  await resetWorkspace(request)
  await approveAll(request)
  const errors = watchConsole(page)
  await signIn(page)

  await page.goto('/outbox')
  await page.getByRole('button', { name: 'Simulate a reply' }).click()
  await page.getByRole('button', { name: 'Unsubscribe', exact: true }).click()
  await page.getByRole('button', { name: 'Record reply' }).click()
  await page.locator('li').nth(1).click()
  await page.getByRole('button', { name: 'Simulate a reply' }).click()
  await page.getByRole('button', { name: 'Interested', exact: true }).click()
  await page.getByRole('button', { name: 'Record reply' }).click()

  await page.goto('/replies')
  await page.getByText('Unsubscribed').first().click()
  await expect(page.getByText('Added to the do-not-contact list. No agent will email them again.')).toBeVisible()
  await page.getByText('Interested').first().click()
  const suggestion = page.getByRole('textbox').last()
  await expect(suggestion).toHaveValue(/(Monday|Tuesday|Wednesday|Thursday|Friday) \d{1,2} \w{3} at 11:00 AM/)
  await page.getByRole('button', { name: 'Send response' }).click()
  await expect(page.getByText(/Responded|Sent/).first()).toBeVisible()

  await page.goto('/settings')
  await expect(page.getByText('Replied asking to unsubscribe', { exact: false })).toBeVisible()
  expect(errors).toEqual([])
})

test('phone view: swipe to approve and reject, undo, then send', async ({ page, request }) => {
  await resetWorkspace(request)
  const live = await liveRunAwaitingApproval(request)
  const errors = watchConsole(page)
  await signIn(page)
  await page.setViewportSize({ width: 390, height: 844 })  // phone width once signed in
  await page.goto(`/approvals/${live.approvalId}/swipe`)
  await expect(page.getByText('Swipe right to approve, left to reject')).toBeVisible()

  const swipe = async (dx: number) => {
    const box = (await page.locator('article').first().boundingBox())!
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2)
    await page.mouse.down()
    await page.mouse.move(box.x + box.width / 2 + dx, box.y + box.height / 2, { steps: 12 })
    await page.mouse.up()
    await page.waitForTimeout(400)
  }
  await swipe(220)
  await swipe(-220)
  await page.getByRole('button', { name: 'Undo last decision' }).click()
  await expect(page.getByText('2 of 15')).toBeVisible()
  for (let i = 0; i < 14; i++) await page.getByRole('button', { name: 'Approve' }).click()
  await expect(page.getByText('All drafts decided')).toBeVisible()
  await page.getByRole('button', { name: 'Send 15 approved' }).click()
  await expect(page).toHaveURL(/\/runs\//)
  const run = await waitRun(request, live.headers, live.runId)  // sending runs in the background
  expect(run.status).toBe('completed')
  expect(errors).toEqual([])
})

test('team: invite someone, they join from the link, deactivation signs them out', async ({ page, browser, request }) => {
  await resetWorkspace(request)
  const errors = watchConsole(page)
  await signIn(page)
  await page.goto('/team')
  await page.getByRole('button', { name: 'Invite someone' }).click()
  await page.getByLabel('Work email').fill('divya@brightpath.example')
  await page.getByLabel('Name (optional)').fill('Divya Nair')
  await page.getByRole('button', { name: 'Send invite' }).click()
  const link = await page.locator('code').first().innerText()
  await page.getByRole('button', { name: 'Done' }).click()
  await expect(page.getByText('Invited, not joined yet')).toBeVisible()

  const guest = await (await browser.newContext()).newPage()
  await guest.goto(link)
  await guest.getByLabel('Choose a password').fill('lantern-river-77')
  await guest.getByRole('button', { name: 'Join and sign in' }).click()
  await expect(guest.getByRole('link', { name: 'Create agent' })).toBeVisible()

  await page.reload()
  await page.locator('div.flex.flex-wrap.items-center.gap-4', { hasText: 'Divya Nair' }).getByRole('button', { name: 'Deactivate' }).click()
  await page.locator('button.btn-danger', { hasText: 'Deactivate' }).click()
  await expect(page.getByRole('button', { name: 'Turn back on' })).toBeVisible()
  await guest.reload()
  await expect(guest.getByRole('button', { name: 'Sign in' })).toBeVisible()
  expect(errors).toEqual([])
})
