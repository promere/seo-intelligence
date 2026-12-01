import { expect, test } from "@playwright/test";

test("configures a project, explores empty data, and monitors a sync job", async ({ page, request }) => {
  const domain = `phase1-${Date.now()}.example.com`;
  await page.goto("/");
  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Add project", exact: true }).first().click();
  await page.getByLabel("Project name").fill("Phase 1 browser test");
  await page.getByLabel("Primary domain").fill(domain);
  await page.getByLabel("Search Console property").fill("sc-domain:" + domain);
  await page.getByRole("button", { name: "Save project" }).click();
  await expect(page.getByRole("heading", { name: "Search Console synchronization" })).toBeVisible();
  const projectId = await page.getByLabel("Project", { exact: true }).inputValue();
  try {
    await page.getByRole("button", { name: "Overview", exact: true }).click();
    await expect(page.getByRole("heading", { name: "No search data in this range" })).toBeVisible();
    await page.getByRole("button", { name: "Keywords", exact: true }).click();
    await expect(page.getByText("No observations match this date range and search.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Export CSV" })).toHaveAttribute("href", /keywords\/export/);
    await page.getByRole("button", { name: "Pages", exact: true }).click();
    await expect(page.getByRole("link", { name: "Export CSV" })).toHaveAttribute("href", /pages\/export/);
    await page.getByRole("button", { name: "Settings", exact: true }).click();
    await page.getByRole("button", { name: "Sync now" }).click();
    await expect(page.getByText("Incremental sync queued.", { exact: false })).toBeVisible();
    await page.getByRole("button", { name: "Sync jobs", exact: true }).click();
    await expect(page.getByRole("button", { name: "incremental", exact: true })).toBeVisible();
  } finally {
    await request.delete(`/api/v1/projects/${projectId}`, { headers: { "X-Requested-With": "XMLHttpRequest" } });
  }
});

test("renders interactive charts and switches the chart metric", async ({ page }) => {
  const project = { id: "chart-test", name: "Chart test", primary_domain: "example.com" };
  await page.route("**/api/v1/projects?page_size=100", route => route.fulfill({
    json: { items: [project], total: 1, total_pages: 1 },
  }));
  await page.route("**/api/v1/projects/chart-test/gsc/sync/status", route => route.fulfill({
    json: { latest_data_date: "2025-01-15" },
  }));
  await page.route("**/api/v1/projects/chart-test/dashboard?*", route => route.fulfill({
    json: {
      has_data: true, disclaimer: "Finalized Search Console observations.",
      kpis: {
        period: { clicks: 14, impressions: 70, ctr: .2, position: 3, keyword_count: 2, page_count: 1,
          covered_days: 2, requested_days: 28, disclosed_query_clicks: 10 },
        comparison: null,
      },
      trend: [
        { date: "2025-01-14", clicks: 6, impressions: 30, ctr: .2, position: 2 },
        { date: "2025-01-15", clicks: 8, impressions: 40, ctr: .2, position: 4 },
      ],
      device_distribution: [{ device: "MOBILE", clicks: 14 }],
      country_distribution: [{ country: "tur", clicks: 14 }],
      position_distribution: { "1-3": 2 },
      data_freshness: { latest_data_date: "2025-01-15", last_sync_at: null },
    },
  }));
  await page.goto("/");
  await page.getByLabel("Project", { exact: true }).selectOption(project.id);
  await expect(page.getByRole("img", { name: "Clicks over time" }).locator("canvas")).toBeVisible();
  await expect(page.getByText("Partial coverage: 2 of 28 days imported.")).toBeVisible();
  await page.getByLabel("Chart metric").selectOption("position");
  await expect(page.getByRole("img", { name: "Average observed position over time" }).locator("canvas")).toBeVisible();
  await page.getByLabel("Interval").selectOption("week");
  await expect(page.getByRole("img", { name: "Average observed position over time" }).locator("canvas")).toBeVisible();
});
