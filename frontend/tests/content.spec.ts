import { expect,test } from "@playwright/test";

test("crawled content is rendered as text and page investigation routes work",async ({page})=>{
  const id="content-fixture";
  const url="https://example.com/";
  const row={url,page_type:"Homepage",language:"en",title:"Example page",main_heading:"Overview",words:10,
       metrics:{},groups:[],topics:[],technical:"Technically indexable",overlap:0};
  await page.route("**/api/v1/projects?page_size=100",route=>route.fulfill({json:{items:[{id,name:"Content fixture",primary_domain:"example.com"}]}}));
  await page.route("**/audit/config",route=>route.fulfill({json:{}}));
  await page.route("**/content/analyses",route=>route.fulfill({json:[]}));
  await page.route("**/content/report?*",route=>route.fulfill({json:{run:"saved",items:[row],total:1,types:["Homepage"],languages:["en"],
    summary:{pages:1,overlap:0,exact_pairs:0,declining:0,investigations:{}},start:"2026-11-01",end:"2026-11-28",crawl_coverage:"Frontier exhausted"}}));
  await page.route("**/content/page?*",route=>route.fulfill({json:{page:row,content:{text:"<script>window.unsafe = true</script>"},related:[],opportunities:[]}}));
  await page.route("**/indexing/url?*",route=>route.fulfill({json:{item:{url,comparison:"Unknown technical evidence"},history:[],review_current:false}}));
  await page.goto("/");
  await page.getByLabel("Project",{exact:true}).selectOption(id);
  await page.getByRole("button",{name:"Content Intelligence",exact:true}).click();
  await page.getByRole("button",{name:url,exact:true}).click();
  await expect(page.getByText(/window.unsafe = true/)).toBeVisible();
  expect(await page.evaluate(()=>Boolean((window as unknown as {unsafe?:boolean}).unsafe))).toBe(false);
  await page.getByRole("button",{name:"Google indexing evidence",exact:true}).click();
  await expect(page.getByRole("heading",{name:"URL investigation"})).toBeVisible();
});
