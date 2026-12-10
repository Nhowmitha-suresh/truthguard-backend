import { defineConfig } from "@playwright/test";
import fs from "fs";

const defaultChromePath = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const customExecutable =
  process.env.PLAYWRIGHT_CHROME_PATH ||
  (fs.existsSync(defaultChromePath) ? defaultChromePath : undefined);

export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  retries: 0,
  use: {
    baseURL: process.env.PLAYWRIGHT_BASE_URL || "http://127.0.0.1:5173",
    headless: true,
    launchOptions: customExecutable ? { executablePath: customExecutable } : undefined,
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
});
