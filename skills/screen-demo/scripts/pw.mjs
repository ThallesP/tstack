// Playwright for scripts outside this directory: import { chromium, devices } from "<this file>".
// A bare "playwright" import fails anywhere else, and the skill only ships playwright-core.
export * from "playwright-core";
