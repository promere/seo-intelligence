import {expect,test} from "@playwright/test";

test("search, scheduled tasks, notifications, backup controls and saved views are navigable",async({page})=>{
  const id="test-local-operations";
  await page.route("**/api/v1/projects?page_size=100",route=>route.fulfill({json:{items:[{id,name:"Fixture",primary_domain:"example.com"}]}}));
  await page.route("**/api/v1/search?*",route=>route.fulfill({json:[{project:id,module:"Reports",label:"Saved SEO report",target:"fixture",id:"fixture"}]}));
  await page.route("**/api/v1/operations/tasks",route=>route.fulfill({json:[{
    key:"sitemaps",config:{enabled:true,cadence:"weekly",hour:3,minute:0,weekday:0,dependency:"Crawler"},
    state:{status:"Completed"},jobs:[],
  }]}));
  await page.route("**/api/v1/notifications",route=>route.fulfill({json:[{
    key:"alert",status:"Open",updated_at:"2026-12-01T00:00:00Z",data:{title:"Observed issue",severity:"Warning",evidence:{}},
  }]}));
  await page.route("**/api/v1/operations/backups",route=>route.fulfill({json:[]}));
  await page.route("**/api/v1/operations/storage/settings",route=>route.fulfill({json:{enabled:false}}));
  await page.route("**/api/v1/views",route=>route.fulfill({json:[{id:"saved",project_id:null,name:"Saved analysis view",config:{}}]}));
  await page.goto("/");
  await page.getByRole("searchbox",{name:"Search intelligence"}).fill("SEO");
  await expect(page.getByRole("button",{name:"Saved SEO report"})).toBeVisible();
  await page.getByRole("searchbox",{name:"Search intelligence"}).fill("");
  await page.getByRole("button",{name:"Operations",exact:true}).click();
  await page.getByRole("button",{name:"sitemaps",exact:true}).click();
  await expect(page.getByRole("button",{name:"Save schedule"})).toBeVisible();
  await page.getByRole("button",{name:"Notifications",exact:true}).click();
  await page.getByRole("button",{name:"Observed issue"}).click();
  await expect(page.getByRole("button",{name:"Save notification decision"})).toBeVisible();
  await page.getByRole("button",{name:"Backups and Retention"}).click();
  await expect(page.getByRole("button",{name:"Preview retention"})).toBeVisible();
  await page.getByRole("button",{name:"Saved Views"}).click();
  await expect(page.getByRole("button",{name:"Saved analysis view"})).toBeVisible();
});
