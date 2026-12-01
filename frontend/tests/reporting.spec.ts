import { expect, test } from "@playwright/test";

test("opens the command center and downloads a stored report", async ({ page }) => {
  const project = { id: "report-fixture", name: "Reporting fixture", primary_domain: "example.com" };
  await page.route("**/api/v1/projects?page_size=100", route => route.fulfill({
    json: { items: [project], total: 1, total_pages: 1 },
  }));
  await page.route("**/api/v1/command?*", route => route.fulfill({json:[{
    id:project.id,name:project.name,domain:project.primary_domain,property:"sc-domain:example.com",
    period:["2026-11-01","2026-11-28"],performance:{period:{clicks:30,impressions:100,ctr:.30,position:7}},
    shortlist:[],workers:{analysis:{status:"Running"}},
  }]}));
  await page.route("**/api/v1/reports/definitions", route => route.fulfill({json:[]}));
  await page.route("**/api/v1/reports/jobs", route => route.fulfill({json:[{
    id:"saved-weekly",status:"completed",progress:100,parameters:{title:"Weekly fixture",start:"2026-11-16",end:"2026-11-22"},
  }]}));
  await page.route("**/api/v1/reports/jobs/saved-weekly", route => route.fulfill({json:{
    id:"saved-weekly",status:"completed",progress:100,
    result:{title:"Weekly fixture",created:"2026-11-30T19:00:00Z",start:"2026-11-16",end:"2026-11-22",prior:"2026-11-09",
      prior_end:"2026-11-15",projects:[{id:project.id,name:project.name,property:"sc-domain:example.com",
        organic:{coverage:{days:7,requested:7},metrics:{clicks:30},context:[]},priorities:[]}],limitations:["Fixture limitation"]},
  }}));
  await page.goto("/");
  await expect(page.getByRole("heading",{name:"SEO Command Center"})).toBeVisible();
  await expect(page.getByText("Clicks 30",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Reports",exact:true}).click();
  await page.getByLabel("Report history").selectOption("saved-weekly");
  await expect(page.getByRole("heading",{name:"Weekly fixture"})).toBeVisible();
  await expect(page.getByRole("link",{name:"Download CSV"})).toHaveAttribute("href",/saved-weekly\/export\?format=csv/);
});
