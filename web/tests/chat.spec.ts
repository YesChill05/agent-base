import { test, expect } from "playwright/test";
for (const width of [1280, 390]) {
  test("生产代理、历史和停止 " + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto("/");
    const input = page.getByLabel("输入消息");
    const button = (name: string) =>
      page.getByRole("button", { name, exact: true });
    await expect(page.getByText("support · 已连接")).toBeVisible();
    // 默认配置没有 rag：不渲染知识库检索开关。
    await expect(page.getByRole("switch")).toHaveCount(0);
    // DESIGN §5: auxiliary text is 13px at every viewport.
    await expect(page.locator(".hint")).toHaveCSS("font-size", "13px");
    const first = "第一问" + width;
    await input.fill(first);
    await input.dispatchEvent("compositionstart");
    await input.press("Enter");
    await expect(page.locator("article")).toHaveCount(0);
    await input.dispatchEvent("compositionend");
    await input.press("Shift+Enter");
    await expect(input).toHaveValue(first + "\n\n");
    await input.press("Enter");
    const log = page.getByRole("log");
    // role="log" wraps the scrolling element, which is the inner .scroll box.
    const scroller = log.locator(".scroll");
    await expect(page.locator("li").filter({ hasText: "第一段" })).toHaveCount(
      1,
    );
    await expect(log).not.toContainText("第二段");
    await scroller.evaluate((el) => (el.scrollTop = 0));
    await expect(button("回到最新消息")).toBeVisible();
    await page.request.post("/api/release");
    await expect(log).toContainText("第二段");
    await expect(log.locator("pre code")).toHaveText("print(42)");
    expect(await scroller.evaluate((el) => el.scrollTop)).toBeLessThan(20);
    await page.reload();
    await expect(log.locator("li")).toHaveCount(61);
    await expect(log.locator("pre code")).toHaveText("print(42)");
    if (width < 760) await button("打开历史").press("Enter");
    await button("新建对话").press("Enter");
    await input.fill("第二问");
    await input.press("Enter");
    await expect(log.locator("li")).toHaveCount(61);
    await button("停止回复").press("Enter");
    await expect(log).toContainText("已停止");
    await page.reload();
    await expect(log).toContainText("已停止");
    if (width < 760) await button("打开历史").press("Enter");
    const scope = width < 760 ? page.locator(".sheet") : page;
    await scope.getByLabel("搜索历史会话").fill(first);
    await scope
      .getByRole("button", { name: first, exact: true })
      .press("Enter");
    if (width < 760) await expect(button("打开历史")).toBeFocused();
    await expect(log).toContainText("第二段");
  });
}
