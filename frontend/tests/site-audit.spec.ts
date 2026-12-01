import { expect, test } from "@playwright/test";

test("opens configured Site Audit and explains a completed crawl", async ({ page }) => {
  const id = "audit-fixture";
  const project = { id, name: "Audit fixture", primary_domain: "example.com" };
  const url = "https://example.com/";
  await page.route("**/api/v1/projects?page_size=100", route => route.fulfill({ json: { items: [project] } }));
  await page.route("**/audit/config", route => route.fulfill({ json: { start_urls: [url], max_urls: 30 } }));
  await page.route("**/audit/runs?page=1", route => route.fulfill({ json: [{ id, date: "2026-11-30T20:00:00", status: "completed" }] }));
  await page.route("**/audit/runs/" + id, route => route.fulfill({ json: {
    status: "completed", counts: { fetched: 1 }, discovered: 1, limit: 30, statuses: { 200: 1 }, depth: { 0: 1 },
    severity: {}, indexability: { "Technically indexable": 1 }, requests: 2, active_seconds: 2, robots: {}, timing: {},
  } }));
  await page.route("**/audit/runs/" + id + "/pages?*", route => route.fulfill({ json: { total: 1, items: [{ url, state: "fetched", status: 200, depth: 0 }] } }));
  await page.route("**/audit/runs/" + id + "/page?*", route => route.fulfill({ json: {
    url, state: "fetched", indexability: "Technically indexable", evidence: { status: 200, html: { title: "Audit example" } }, incoming: [], history: [],
  } }));
  await page.goto("/");
  await page.getByLabel("Project", { exact: true }).selectOption(id);
  await page.getByRole("button", { name: "Site Audit", exact: true }).click();
  await expect(page.getByText(/Crawl completed/)).toBeVisible();
  await expect(page.getByText("URL crawl states", { exact: true })).toBeVisible();
  await page.getByRole("navigation", { name: "Site audit navigation" }).getByRole("button", { name: "Pages", exact: true }).click();
  await page.getByRole("button", { name: url, exact: true }).click();
  await expect(page.getByRole("heading", { name: "URL evidence" })).toBeVisible();
  await expect(page.getByText(/Audit example/)).toBeVisible();
  await expect(page.getByRole("link", { name: "Export pages CSV" })).toHaveAttribute("href", /export\/pages/);
});
