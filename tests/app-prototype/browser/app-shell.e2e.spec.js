const { test, expect } = require("@playwright/test");

test("shell navigation exposes the sample-only fixture catalogue", async ({ page }) => {
  const externalRequests = [];
  page.on("request", request => {
    if (!request.url().startsWith("http://127.0.0.1:4173/")) {
      externalRequests.push(request.url());
    }
  });

  await page.goto("/");
  await expect(page.getByRole("heading", { name: "Football intelligence" })).toBeVisible();
  await page.locator('.nav-item[data-view="fixtures"]').click();

  await expect(page.getByRole("heading", { name: "Fixtures" })).toBeVisible();
  await expect(page.locator("#all-fixtures .fixture-row")).toHaveCount(6);
  await expect(page.locator("#data-provider-status")).toContainText("not verified");
  await expect(page.locator("#fixture-validation-status")).toContainText("freshness_unknown");
  expect(externalRequests).toEqual([]);
});

test("research export can be prepared locally but is never submitted", async ({ page }) => {
  const outboundRequests = [];
  page.on("request", request => {
    if (request.method() !== "GET" || !request.url().startsWith("http://127.0.0.1:4173/")) {
      outboundRequests.push({ method: request.method(), url: request.url() });
    }
  });

  await page.goto("/");
  await page.locator('.nav-item[data-view="fixtures"]').click();
  await page.locator('[data-select="fx-101"]').click();
  await page.locator('.nav-item[data-view="builder"]').click();

  const market = page.locator('[data-market-fixture="fx-101"]');
  await expect(market).toBeVisible();
  await market.selectOption("over_2_5");

  const downloadPromise = page.waitForEvent("download");
  await page.locator("#export-research-set").click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^omegaplus-research-set-.*\.json$/);
  await expect(page.locator("#export-status")).toContainText("not submitted");

  await page.locator('.nav-item[data-view="history"]').click();
  await expect(page.locator("#request-history-count")).toHaveText("1");
  await expect(page.locator("#request-history-list")).toContainText("prepared");
  await expect(page.locator("#request-history-list")).toContainText("Northbridge FC vs Harbour Athletic");

  expect(outboundRequests).toEqual([]);
});

test("forecast readiness stays blocked and does not create a network request", async ({ page }) => {
  const outboundRequests = [];
  page.on("request", request => {
    if (request.method() !== "GET" || !request.url().startsWith("http://127.0.0.1:4173/")) {
      outboundRequests.push({ method: request.method(), url: request.url() });
    }
  });

  await page.goto("/");
  await page.locator('.nav-item[data-view="predictions"]').click();
  await page.locator("#check-forecast-readiness").click();

  await expect(page.locator("#forecast-request-status")).toContainText("not submitted");
  await expect(page.locator("#forecast-request-status")).toContainText("provider");
  await expect(page.locator("#prediction-provider-status")).toContainText("not configured");
  expect(outboundRequests).toEqual([]);
});
