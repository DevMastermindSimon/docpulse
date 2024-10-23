import { readFile } from "node:fs/promises";
import { expect, test } from "@playwright/test";

const tinyPng = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lWQAAAAASUVORK5CYII=",
  "base64",
);

test("demo login, PDF review, upload, correction, and export", async ({ page }) => {
  const filename = `browser-smoke-${Date.now()}.png`;
  let uploadedId: string | undefined;
  try {
    await page.goto("/login");
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByRole("heading", { name: "Good to see you." })).toBeVisible();

    await page.goto("/review-queue");
    await expect(page.getByRole("heading", { name: /review queue/i })).toBeVisible();
    await page.getByRole("link", { name: "Open" }).first().click();
    await expect(page.locator(".viewer canvas")).toBeVisible({ timeout: 30_000 });
    await page.screenshot({ path: "../../docs/review-interface.png", fullPage: true });

    await page.goto("/documents/upload");
    await page.getByLabel("Extraction schema").selectOption({ label: "Vendor Invoice" });
    await page.locator('input[type="file"]').setInputFiles({
      name: filename,
      mimeType: "image/png",
      buffer: tinyPng,
    });
    await page.getByRole("button", { name: /Upload and extract/ }).click();
    await expect(page.getByText("Batch queued.")).toBeVisible({ timeout: 30_000 });

    const findUploaded = async () => {
      const response = await page.request.get(`/api/v1/documents?search=${filename}`);
      if (!response.ok()) return undefined;
      const data = await response.json();
      return data.items?.[0];
    };
    await expect.poll(async () => (await findUploaded())?.status, { timeout: 30_000 }).toMatch(
      /extracted|review_required/,
    );
    uploadedId = (await findUploaded()).id;
    await page.goto(`/documents/${uploadedId}`);
    await expect(page.getByRole("heading", { name: filename })).toBeVisible();
    await expect(page.getByRole("heading", { name: "Extracted fields" })).toBeVisible();
    await page.locator(".review-field input").first().fill("Browser corrected");
    await page.getByRole("button", { name: "Save corrections" }).click();
    await expect(page.getByText("Corrections saved")).toBeVisible();
    await page.getByRole("button", { name: "Mark reviewed" }).click();
    await expect(page.getByText("Document marked reviewed")).toBeVisible();

    await page.goto("/export");
    await page.getByLabel("Schema").selectOption({ label: "Vendor Invoice" });
    const downloadPromise = page.waitForEvent("download");
    await page.getByRole("button", { name: "Generate export" }).click();
    const download = await downloadPromise;
    const content = await readFile(await download.path(), "utf-8");
    expect(content).toContain("Browser corrected");
  } finally {
    if (uploadedId) await page.request.delete(`/api/v1/documents/${uploadedId}`);
  }
});
