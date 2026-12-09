import { randomBytes } from 'node:crypto'
import { expect, test } from '@playwright/test'
import type { APIRequestContext, Page } from '@playwright/test'

type Account = { id: number; username: string; password: string }

async function createAccount(request: APIRequestContext, username: string): Promise<Account> {
  const password = randomBytes(24).toString('base64url')
  const registration = await request.post('/api/auth/register/', {
    data: { username, password1: password, password2: password },
  })
  expect(registration.status(), 'register disposable account').toBe(201)
  const data = await registration.json() as { id: number }
  return { username, password, id: data.id }
}

async function bearer(request: APIRequestContext, account: Account) {
  const response = await request.post('/api/auth/login/', {
    data: { username: account.username, password: account.password },
  })
  expect(response.status(), 'authenticate disposable account').toBe(200)
  const pair = await response.json() as { access_token: string }
  return { Authorization: 'Bearer ' + pair.access_token }
}

async function signIn(page: Page, account: Account, project: string) {
  await page.goto('/login')
  await page.getByLabel('Username', { exact: true }).fill(account.username)
  await page.getByLabel('Password', { exact: true }).fill(account.password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(page.getByRole('heading', { name: 'My projects' })).toBeVisible({ timeout: 20_000 })
  await page.locator('.project-card').filter({ hasText: project }).click()
}

function workspaceLink(page: Page, name: string) {
  return page.getByRole('navigation', { name: 'Workspace navigation' }).getByRole('link', { name, exact: true })
}

function currentStatus(page: Page, name: string) {
  return page.locator('.issue-identifiers').getByText(name, { exact: true })
}

test('lead, developer and QA complete a real issue workflow', async ({ request, browser, baseURL }) => {
  test.setTimeout(90_000)
  const suffix = randomBytes(4).toString('hex')
  const lead = await createAccount(request, 'workflow-lead-' + suffix)
  const developer = await createAccount(request, 'workflow-dev-' + suffix)
  const qa = await createAccount(request, 'workflow-qa-' + suffix)
  const headers = await bearer(request, lead)
  const name = 'Checkout workflow ' + suffix
  const creation = await request.post('/api/projects/', {
    headers,
    data: { name, key: 'WF' + suffix.toUpperCase(), description: 'Isolated Playwright workflow fixture.' },
  })
  expect(creation.status(), 'create disposable project').toBe(201)
  const project = await creation.json() as { id: number }
  for (const [account, role] of [[developer, 'DEVELOPER'], [qa, 'QA']] as const) {
    const response = await request.post(`/api/projects/${project.id}/members/`, {
      headers, data: { user_id: account.id, role },
    })
    expect(response.status(), 'create project membership').toBe(201)
  }

  const leadPage = await browser.newPage({ baseURL })
  const developerPage = await browser.newPage({ baseURL })
  const qaPage = await browser.newPage({ baseURL })
  const title = 'Order confirmation duplicate ' + suffix
  try {
    await signIn(leadPage, lead, name)
    await workspaceLink(leadPage, 'All issues').click()
    await leadPage.getByRole('link', { name: 'Report issue', exact: true }).click()
    await leadPage.getByLabel('Title', { exact: true }).fill(title)
    await leadPage.getByLabel('Description', { exact: true }).fill('Order confirmation sends twice after a retry.')
    await leadPage.getByLabel('Steps to reproduce', { exact: true }).fill('Place an order and retry the confirmation request.')
    await leadPage.getByLabel('Expected result', { exact: true }).fill('A single confirmation is sent.')
    await leadPage.getByLabel('Actual result', { exact: true }).fill('Two confirmation messages arrive.')
    const issueResponse = leadPage.waitForResponse((response) =>
      response.url().endsWith(`/api/projects/${project.id}/bugs/`) && response.request().method() === 'POST',
    )
    await leadPage.getByRole('button', { name: 'Report issue', exact: true }).click()
    const response = await issueResponse
    expect(response.status()).toBe(201)
    const bug = await response.json() as { id: number }
    await expect(leadPage.getByRole('heading', { name: title })).toBeVisible()
    await expect(currentStatus(leadPage, 'New')).toBeVisible()

    await leadPage.getByRole('button', { name: 'Triage issue', exact: true }).click()
    const triage = leadPage.getByRole('dialog', { name: 'Triage issue' })
    await triage.getByLabel('Developer').selectOption(String(developer.id))
    await triage.getByLabel('Severity').selectOption('HIGH')
    await triage.getByLabel('Priority').selectOption('URGENT')
    await triage.getByRole('button', { name: 'Triage issue', exact: true }).click()
    await expect(currentStatus(leadPage, 'Triaged')).toBeVisible()

    await signIn(developerPage, developer, name)
    await workspaceLink(developerPage, 'My assignments').click()
    await developerPage.getByRole('link', { name: title, exact: true }).click()
    await developerPage.getByRole('button', { name: 'Start work', exact: true }).click()
    await developerPage.getByRole('dialog', { name: 'Start work' }).getByRole('button', { name: 'Start work' }).click()
    await expect(currentStatus(developerPage, 'In progress')).toBeVisible()

    async function submitFix(summary: string) {
      await developerPage.getByRole('button', { name: 'Submit fix', exact: true }).click()
      const submit = developerPage.getByRole('dialog', { name: 'Submit fix' })
      await submit.getByLabel('Fix summary', { exact: true }).fill(summary)
      await submit.getByLabel('Verification instructions', { exact: true }).fill('Retry the confirmation request.')
      await submit.getByRole('button', { name: 'Submit fix', exact: true }).click()
      await expect(currentStatus(developerPage, 'Ready for QA')).toBeVisible()
    }

    await submitFix('Deduplicate completed orders.')
    await expect(developerPage.getByRole('button', { name: 'Pass QA', exact: true })).toHaveCount(0)

    await signIn(qaPage, qa, name)
    await workspaceLink(qaPage, 'QA queue').click()
    await qaPage.getByRole('link', { name: title, exact: true }).click()
    await qaPage.getByRole('button', { name: 'Fail QA', exact: true }).click()
    const fail = qaPage.getByRole('dialog', { name: 'Fail QA' })
    await fail.getByLabel('Verification notes').fill('Interrupted requests still create duplicates.')
    await fail.getByRole('button', { name: 'Fail QA', exact: true }).click()
    await expect(currentStatus(qaPage, 'In progress')).toBeVisible()

    await developerPage.getByRole('button', { name: 'Refresh issue', exact: true }).click()
    await expect(currentStatus(developerPage, 'In progress')).toBeVisible()
    await submitFix('Guard both completed and interrupted retries.')
    const qaHeaders = await bearer(request, qa)
    const stale = await request.post(`/api/projects/${project.id}/bugs/${bug.id}/verify/`, {
      headers: qaHeaders, data: { result: 'PASS', fix_attempt: 1, notes: 'Stale review attempt.' },
    })
    expect(stale.status(), 'backend rejects verification of the superseded attempt').toBe(409)

    await qaPage.getByRole('button', { name: 'Refresh issue', exact: true }).click()
    await expect(qaPage.getByText('Guard both completed and interrupted retries.', { exact: true })).toBeVisible()
    await qaPage.getByRole('button', { name: 'Pass QA', exact: true }).click()
    const pass = qaPage.getByRole('dialog', { name: 'Pass QA' })
    await pass.getByLabel('Verification notes').fill('Both retry paths now send a single confirmation.')
    await pass.getByRole('button', { name: 'Pass QA', exact: true }).click()
    await expect(currentStatus(qaPage, 'Closed')).toBeVisible()

    await qaPage.getByRole('button', { name: 'Reopen issue', exact: true }).click()
    const reopen = qaPage.getByRole('dialog', { name: 'Reopen issue' })
    await reopen.getByLabel('Reason', { exact: true }).fill('Check confirmation delivery under concurrent load.')
    await reopen.getByRole('button', { name: 'Reopen issue', exact: true }).click()
    await expect(currentStatus(qaPage, 'In progress')).toBeVisible()
  } finally {
    await Promise.all([leadPage.close(), developerPage.close(), qaPage.close()])
  }
})
