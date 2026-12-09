import { randomUUID } from "node:crypto";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const password = "BugNova synthetic E2E!84";

function bearer(token: string) {
  return { Authorization: "Bearer " + token };
}

async function registerFixture(request: APIRequestContext, username: string) {
  const response = await request.post("/api/auth/register/", {
    data: { username, password1: password, password2: password },
  });
  expect(response.status(), "fixture registration").toBe(201);
  const data = await response.json() as { id: number };
  return data.id;
}

async function getAccessToken(request: APIRequestContext, username: string) {
  const response = await request.post("/api/auth/login/", { data: { username, password } });
  expect(response.status(), "fixture login").toBe(200);
  const data = await response.json() as { access_token: string };
  return data.access_token;
}

async function navigateInApp(page: Page, pathname: string) {
  await page.locator("a[href='" + pathname + "']").filter({ visible: true }).first().click();
  await expect.poll(() => new URL(page.url()).pathname).toBe(pathname);
}

test("registers, manages project membership, approves only a verified release, and signs out", async ({ request, page }) => {
  test.setTimeout(90_000);
  const nonce = randomUUID().replaceAll("-", "").slice(0, 10);
  const lead = "e2e_lead_" + nonce;
  const developer = "e2e_dev_" + nonce;
  const qa = "e2e_qa_" + nonce;

  await page.goto("/projects");
  await expect(page.getByRole("heading", { name: "Sign in to BugNova" })).toBeVisible();
  await page.getByRole("link", { name: "Create an account" }).click();
  await page.getByLabel("Username").fill(lead);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Sign in to BugNova" })).toBeVisible();

  const developerId = await registerFixture(request, developer);
  const qaId = await registerFixture(request, qa);
  const leadToken = await getAccessToken(request, lead);
  const developerToken = await getAccessToken(request, developer);
  const qaToken = await getAccessToken(request, qa);
  const projectName = "Workspace E2E " + nonce;
  const createdProject = await request.post("/api/projects/", {
    headers: bearer(leadToken), data: { name: projectName, key: "E" + nonce.toUpperCase() },
  });
  expect(createdProject.status(), "fixture project").toBe(201);
  const { id: projectId } = await createdProject.json() as { id: number };
  const projectPath = "/projects/" + projectId;
  const apiProjectPath = "/api" + projectPath;

  await page.getByLabel("Username").fill(lead);
  await page.getByLabel("Password", { exact: true }).fill(password);
  const loginResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/auth/login/" && response.request().method() === "POST");
  const profileResponse = page.waitForResponse((response) =>
    new URL(response.url()).pathname === "/api/auth/me/" && response.request().method() === "GET");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  expect((await loginResponse).status(), "browser login").toBe(200);
  expect((await profileResponse).status(), "authenticated profile").toBe(200);
  await expect(page).toHaveURL(/\/projects$/);
  await navigateInApp(page, projectPath);
  await navigateInApp(page, projectPath + "/team");

  for (const [userId, role, username] of [[developerId, "DEVELOPER", developer], [qaId, "QA", qa]] as const) {
    await page.getByRole("button", { name: "Add member" }).click();
    const dialog = page.getByRole("dialog", { name: "Add project member" });
    await dialog.getByLabel("User ID").fill(String(userId));
    await dialog.getByLabel("Project role").selectOption(role);
    await dialog.getByRole("button", { name: "Add member" }).click();
    await expect(dialog).toBeHidden();
    await expect(page.getByText(username, { exact: true })).toBeVisible();
  }

  const report = await request.post(apiProjectPath + "/bugs/", {
    headers: bearer(qaToken),
    data: {
      title: "Receipt download returns an empty file",
      description: "A paid invoice produces an empty PDF",
      steps_to_reproduce: "Open a paid invoice and download the receipt.",
      expected_result: "A PDF containing the paid invoice is downloaded.",
      actual_result: "A zero-byte document is downloaded.",
    },
  });
  expect(report.status(), "fixture bug").toBe(201);
  const { id: bugId } = await report.json() as { id: number };
  const bugPath = apiProjectPath + "/bugs/" + bugId + "/";

  await navigateInApp(page, projectPath + "/releases");
  await page.getByRole("button", { name: "Create release" }).click();
  const create = page.getByRole("dialog", { name: "Create release" });
  await create.getByLabel("Version").fill("1.4.0");
  await create.getByRole("button", { name: "Create release" }).click();
  await expect(page.getByRole("heading", { name: "v1.4.0" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve release" })).toBeDisabled();

  await page.getByRole("button", { name: "Add issue" }).click();
  const scope = page.getByRole("dialog", { name: "Add issue to release" });
  await scope.getByLabel("Issue ID").fill(String(bugId));
  await scope.getByLabel("Reason").fill("Verification required for version 1.4.0.");
  await scope.getByRole("button", { name: "Add issue" }).click();
  await expect(scope).toBeHidden();
  await expect(page.getByText("Bug has not been triaged.", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Approve release" })).toBeDisabled();

  expect((await request.post(bugPath + "triage/", {
    headers: bearer(leadToken), data: { severity: "HIGH", priority: "NORMAL", assignee_id: developerId },
  })).status()).toBe(200);
  expect((await request.post(bugPath + "start/", { headers: bearer(developerToken) })).status()).toBe(200);
  expect((await request.post(bugPath + "submit-fix/", {
    headers: bearer(developerToken), data: {
      fix_summary: "Read the persisted invoice PDF when streaming the response.",
      verification_instructions: "Download a receipt and confirm that its text is present.",
    },
  })).status()).toBe(200);
  expect((await request.post(bugPath + "verify/", {
    headers: bearer(qaToken), data: { result: "PASS", fix_attempt: 1, notes: "Receipt contains the paid invoice." },
  })).status()).toBe(200);

  await navigateInApp(page, projectPath + "/releases");
  await page.getByRole("link", { name: "v1.4.0" }).click();
  await expect(page.getByRole("button", { name: "Approve release" })).toBeEnabled();
  await page.getByRole("button", { name: "Approve release" }).click();
  const approve = page.getByRole("dialog", { name: "Approve v1.4.0?" });
  await approve.getByRole("button", { name: "Approve release" }).click();
  await expect(page.getByText("Scope is locked for this released version.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove" })).toHaveCount(0);
  expect((await request.patch(bugPath + "target-release/", {
    headers: bearer(leadToken), data: { target_release_id: null, reason: "Verify release scope is immutable." },
  })).status()).toBe(409);

  await navigateInApp(page, "/settings");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("heading", { name: "Account settings" })).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.getByRole("dialog", { name: "Sign out of BugNova?" })
    .getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Sign in to BugNova" })).toBeVisible();
});
