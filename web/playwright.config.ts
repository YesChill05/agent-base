import { defineConfig } from "playwright/test";
export default defineConfig({
  workers: 1,
  use: { baseURL: "http://127.0.0.1:3219" },
  webServer: [
    {
      command:
        ".venv/bin/python -m uvicorn tests.browser_api:app --host 127.0.0.1 --port 8000",
      port: 8000,
      cwd: "..",
    },
    { command: "npm run start -- -H 127.0.0.1 -p 3219", port: 3219 },
  ],
});
