import { expect, test } from '@playwright/test'
import { randomUUID } from 'node:crypto'

test('creates a project and updates real analytics after a bug report, with mobile navigation and theme', async ({ page, request }) => {
  test.setTimeout(150_000)
  const suffix = randomUUID().slice(0, 8)
  const username = `analytics_${suffix}`
  const password = `Fixture-${randomUUID()}`
  const registration = await request.post('/api/auth/register/', {
    data: { username, email: `${username}@example.test`, password1: password, password2: password },
  })
  expect(registration.status()).toBe(201)
  await page.goto('/login')
  await page.getByLabel('Username', { exact: true }).fill(username)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: /sign in/i }).click()
  await expect(page.getByRole('heading', { name: 'My projects' })).toBeVisible({ timeout: 20_000 })

  await page.getByRole('button', { name: 'Create project', exact: true }).click()
  const projectForm = page.getByRole('dialog', { name: 'Create project' })
  await projectForm.getByLabel('Project name').fill('Analytics verification')
  await projectForm.getByLabel('Project key').fill('a')
  const projectCreated = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/projects/' && response.request().method() === 'POST',
  )
  await projectForm.getByRole('button', { name: 'Create project', exact: true }).click()
  const projectResponse = await projectCreated
  expect(projectResponse.status()).toBe(201)
  const { id, key, my_role } = await projectResponse.json() as { id: number; key: string; my_role: string }
  expect(key).toBe('A')
  expect(my_role).toBe('LEAD')

  const nav = page.getByRole('navigation', { name: 'Workspace navigation' })
  const totalIssues = page.locator('.metric').filter({ hasText: 'Total issues' }).locator('strong')
  await page.getByRole('link', { name: /Analytics verification/ }).click()
  await expect(page.getByRole('heading', { name: 'Project overview' })).toBeVisible()
  await expect(totalIssues).toHaveText('0')

  await nav.getByRole('link', { name: 'All issues', exact: true }).click()
  await page.getByRole('link', { name: 'Report issue', exact: true }).click()
  await page.getByLabel('Title', { exact: true }).fill('Calendar ignores timezone')
  await page.getByLabel('Description', { exact: true }).fill('The calendar displays the previous day.')
  await page.getByLabel('Steps to reproduce', { exact: true }).fill('Open the calendar in Asia/Karachi.')
  await page.getByLabel('Expected result', { exact: true }).fill('The correct day is shown.')
  await page.getByLabel('Actual result', { exact: true }).fill('The previous day is shown.')
  const issueCreated = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/projects/' + id + '/bugs/' && response.request().method() === 'POST',
  )
  await page.getByRole('button', { name: 'Report issue', exact: true }).click()
  expect((await issueCreated).status()).toBe(201)
  await expect(page.getByRole('heading', { name: 'Calendar ignores timezone' })).toBeVisible()

  const summaryUpdated = page.waitForResponse(response =>
    new URL(response.url()).pathname === '/api/projects/' + id + '/analytics/summary/',
    { timeout: 30_000 },
  )
  await nav.getByRole('link', { name: 'Overview', exact: true }).click()
  const updated = await summaryUpdated
  expect(updated.status()).toBe(200)
  const summary = await updated.json() as { summary: { total_bugs: number } }
  expect(summary.summary.total_bugs).toBe(1)
  await expect(totalIssues).toHaveText('1')
  await expect(page.getByRole('img', { name: 'Historical daily closing balance of open bugs' })).toBeVisible()
  await page.getByRole('link', { name: 'Analytics', exact: true }).click()
  const trend = page.waitForResponse(response => response.url().includes('/analytics/trends/') && response.url().includes('days=7'))
  await page.getByRole('button', { name: '7 days', exact: true }).click()
  const data = await (await trend).json() as { series: { reported: number }[]; timezone: string }
  expect(data.series).toHaveLength(7)
  expect(data.series.reduce((sum, day) => sum + day.reported, 0)).toBe(1)
  expect(data.timezone).toBe('Asia/Karachi')
  await expect(page.getByRole('heading', { name: 'Open issues over time' })).toBeVisible()

  await page.getByRole('button', { name: 'Change theme' }).click()
  await page.getByRole('menuitemradio', { name: 'Light' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: 'Open navigation' }).click()
  await expect(page.getByRole('navigation', { name: 'Workspace navigation' })).toBeVisible()
  await page.getByRole('link', { name: 'All issues', exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/projects/${id}/issues$`))
})
