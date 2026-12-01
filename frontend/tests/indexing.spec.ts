import { expect,test } from "@playwright/test";

test("shows recorded Google indexing separately from technical observations",async ({page})=>{
  const project = {id:"index-fixture",name:"Index fixture",primary_domain:"example.com"};
  const url="https://example.com/";
  await page.route("**/api/v1/projects?page_size=100",route=>route.fulfill({json:{items:[project]}}));
  await page.route("**/audit/config",route=>route.fulfill({json:{}}));
  await page.route("**/indexing?*",route=>route.fulfill({json:{
    known:1,inspected:1,coverage:1,stale:0,categories:{Indexed:1},matrix:{"Indexable and indexed":1},queue:{},
    budget:{used:1,limit:200},total:1,items:[{url,sources:["sitemap","inspection"],comparison:"Indexable and indexed",
    technical:{indexability:"Technically indexable",date:"2026-11-29"},inspection:{category:"Indexed",checked_at:"2026-11-30"}}],
  }}));
  await page.goto("/");
  await page.getByLabel("Project",{exact:true}).selectOption(project.id);
  await page.getByRole("button",{name:"Indexing",exact:true}).click();
  await expect(page.getByText("Google indexing status distribution")).toBeVisible();
  await expect(page.getByRole("cell",{name:"Technically indexable",exact:true})).toBeVisible();
  await expect(page.getByRole("cell",{name:"Indexed",exact:true})).toBeVisible();
});
