import { chromium } from "playwright";
import { pathToFileURL } from "node:url";
const [input, output] = process.argv.slice(2);
if (!input || !output) process.exit(2);
const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ javaScriptEnabled: false });
  await page.route("**/*", route => route.request().url() === pathToFileURL(input).href ? route.continue() : route.abort());
  await page.goto(pathToFileURL(input).href);
  await page.pdf({ path: output, printBackground: true, format: "A4", margin: { top: "14mm", bottom: "14mm", left: "12mm", right: "12mm" } });
} finally { await browser.close(); }
