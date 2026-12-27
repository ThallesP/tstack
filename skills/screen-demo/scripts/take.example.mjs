// Example take. Edit the URL, locators and beats, then: node take.mjs
import { session } from "__S__/recorder.mjs";

const s = await session({
  out: "/tmp/demo/take", // frames + timeline.json + assets, read by compose.py
  address: "app.example.com", // what the fake address bar shows
  // storageState: "/tmp/demo/state.json", // a logged-in user, or log in below
  // hide: [".dev-banner"],
});
const { page } = s;

// Off camera: navigate, log in, wait for the data.
await page.goto("http://localhost:3000/dashboard");
// await page.fill("#email", "demo@example.com"); await page.fill("#password", "…"); await page.click("text=Sign in");
await page.getByRole("heading", { name: "Dashboard" }).waitFor();
await s.wait(800);

await s.start();
await s.wait(400); // a beat to take the page in, no more

// 1. Open a section. Loading is fast-forwarded.
await s.to(page.getByRole("link", { name: "Reports" }), { click: true });
let done = s.fast(5);
await page.getByText("Revenue").waitFor();
done();
await s.wait(300);

// 2. Zoom on the numbers, sweep the cursor over the chart, zoom back out.
await s.zoomTo(page.locator(".stats"), 1.5);
const chart = await page.locator("svg").first().boundingBox();
await s.move(chart.x + chart.width * 0.2, chart.y + chart.height / 2);
await s.move(chart.x + chart.width * 0.9, chart.y + chart.height / 2, 1600);
await s.wait(600);
s.zoom(1);

// 3. Filter, open a row, zoom on what it opened.
await s.type(page.getByPlaceholder("Search"), "acme");
const row = page.getByRole("row", { name: /acme/i }).first();
done = s.fast(5);
await row.waitFor();
done();
await s.to(row, { fx: 0.2, click: true });
await s.zoomTo(page.getByRole("dialog"), 1.4);
await s.wait(1500);
s.zoom(1);

await s.wait(700); // let the camera settle before the end
await s.stop();
