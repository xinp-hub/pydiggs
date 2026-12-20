import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { expect, test } from "@playwright/test";

// The fixtures the Pyodide smokes use, and CPython's answers for them when CI provides
// them (tests/pyodide/cases.py). Without goldens, only the shape is checked.
const fixtures = new URL("../../../tests/pyodide/fixtures/", import.meta.url);
const FIXTURES = ["casing_units.xml", "markup_in_value.xml"];
const goldensPath = process.env.PYDIGGS_GOLDENS;
const goldens: Record<string, string> | undefined = goldensPath
  ? JSON.parse(readFileSync(goldensPath, "utf8"))
  : undefined;
const MARKUP = '<img src=x onerror="alert(document.domain)">';

test("the packed package runs pyDIGGS in a Web Worker, as CPython does", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (entry) => {
    if (entry.type() === "error") problems.push(entry.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("dialog", (dialog) => {
    problems.push(`a dialog opened: ${dialog.message()}`);
    void dialog.dismiss();
  });

  await page.goto("/");

  // Loading: the integrity-checked loader, the bundled worker, every stage in order.
  await expect(page.locator("#status")).toHaveText("ready");
  await expect(page.locator("#stages")).toHaveText("runtime,packages,pydiggs,warm-up");
  const versions = JSON.parse((await page.locator("#versions").textContent()) ?? "{}");
  expect(Object.keys(versions).sort()).toEqual(["lxml", "pydiggs", "pyodide"]);
  // Only a cross-origin isolated page can share the interrupt buffer with its worker.
  await expect(page.locator("#interruptible")).toHaveText(process.env.PYDIGGS_ISOLATED === "1" ? "true" : "false");

  for (const name of FIXTURES) {
    await page.locator("#file").setInputFiles(fileURLToPath(new URL(name, fixtures)));
    await expect(page.locator("#result-status")).toHaveText(`done:${name}`);
    const findings = JSON.parse((await page.locator("#findings").textContent()) ?? "null");
    const model = JSON.parse((await page.locator("#model").textContent()) ?? "null");
    if (goldens) {
      expect(findings).toEqual(JSON.parse(goldens[name]!));
      expect(model).toEqual(JSON.parse(goldens[`read:${name}`]!));
    } else {
      expect(findings.format).toBe("diggs-findings");
      expect(model.source.name).toBe(name);
    }
  }

  // AGS4 in the tab: converted to DIGGS and checked, equal to CPython's service layer,
  // and the decoded XML is the converter's own.
  const ags4 = "site_tier_a.ags";
  await page.locator("#file").setInputFiles(fileURLToPath(new URL(ags4, fixtures)));
  await expect(page.locator("#result-status")).toHaveText(`done:${ags4}`);
  const conversion = JSON.parse((await page.locator("#conversion").textContent()) ?? "null");
  const ags4Findings = JSON.parse((await page.locator("#findings").textContent()) ?? "null");
  const convertedXml = (await page.locator("#converted-xml").textContent()) ?? "";
  if (goldens) {
    expect(conversion).toEqual(JSON.parse(goldens[`service-convert:${ags4}`]!));
    expect(ags4Findings).toEqual(JSON.parse(goldens[`service-ags4-check:${ags4}`]!));
    expect(convertedXml).toBe(goldens[`convert:${ags4}`]);
  } else {
    expect(conversion.output_name).toBe("site_tier_a.xml");
    expect(convertedXml).toContain("<Diggs");
  }

  // Markup in an element value stays text: it is in a message, and no element was made.
  await expect(page.locator("#messages")).toContainText(MARKUP);
  await expect(page.locator("#messages img")).toHaveCount(0);

  // No CSP violation, no uncaught error, no dialog.
  expect(problems).toEqual([]);
});

test("the Vue recipe: a composable over one shared worker, as CPython does", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (entry) => {
    if (entry.type() === "error") problems.push(entry.text());
  });
  page.on("pageerror", (error) => problems.push(error.message));
  await page.goto("/vue.html");
  await expect(page.locator("#status")).toHaveText("ready");
  const name = FIXTURES[1]!;
  await page.locator("#file").setInputFiles(fileURLToPath(new URL(name, fixtures)));
  await expect(page.locator("#result-status")).toHaveText(`done:${name}`);
  const findings = JSON.parse((await page.locator("#findings").textContent()) ?? "null");
  if (goldens) expect(findings).toEqual(JSON.parse(goldens[name]!));
  await expect(page.locator("#messages")).toContainText(MARKUP);
  await expect(page.locator("#messages img")).toHaveCount(0);
  expect(problems).toEqual([]);
});

test("the pinned loader refuses a modified self-hosted lock before loading packages", async ({ page, context, browserName }) => {
  test.skip(browserName !== "chromium" || process.env.PYDIGGS_SELF_HOSTED !== "1", "vendored Chromium worker");
  let requests = 0;
  await context.route("**/pyodide-lock.json", async (route) => {
    requests++;
    const original = await route.fetch();
    // Appending whitespace preserves the JSON and every package digest.
    await route.fulfill({ response: original, body: (await original.text()) + " " });
  });
  await page.goto("/");
  await expect(page.locator("#status")).toHaveText(/^(ready|failed)$/);
  expect(requests).toBe(1);
  expect(await page.locator("#status").textContent()).toBe("failed");
  expect(await page.locator("#error").textContent()).toContain("pyodide-lock.json");

  // An explicit loader hash delegates the operator's own lock to that loader.
  await page.goto("/?custom-loader");
  await expect(page.locator("#status")).toHaveText("ready");
  expect(requests).toBe(2);
});
