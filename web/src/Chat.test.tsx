// @vitest-environment jsdom
import {
  fireEvent,
  render,
  screen,
  waitFor,
  cleanup,
} from "@testing-library/react";
import { it, expect, vi, afterEach } from "vitest";
import { ReadableStream as NodeStream } from "node:stream/web";
import Chat from "./Chat";

// jsdom has no Element.scrollTo. Streamdown calls it from a requestAnimationFrame
// callback while a code block streams, which can fire mid-test and surface as
// an uncaught "scrollTo is not a function".
Element.prototype.scrollTo ??= () => {};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  localStorage.clear();
});

it("中文输入、流式 Markdown、停止、重试和恢复历史", async () => {
  let writer!: ReadableStreamDefaultController<Uint8Array>;
  let attempts = 0;
  function emit(event: object) {
    writer.enqueue(new TextEncoder().encode(JSON.stringify(event) + "\n"));
  }
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options?: RequestInit) => {
      if (path === "/api/agent") return Response.json({ name: "support" });
      if (path === "/api/sessions")
        return Response.json(
          options?.method
            ? { id: "abc" }
            : [
                {
                  id: "old",
                  title: "手册",
                  updated_at: new Date().toISOString(),
                },
              ],
        );
      if (path.endsWith("/messages"))
        return Response.json([
          {
            id: "past",
            role: "assistant",
            content: "**历史回复**",
            status: "done",
          },
        ]);
      if (path.includes("/interrupt")) {
        emit({ type: "interrupted" });
        writer.close();
        return Response.json({ interrupted: true });
      }
      attempts++;
      return new Response(
        new NodeStream<Uint8Array>({
          start(controller) {
            writer = controller as ReadableStreamDefaultController<Uint8Array>;
            emit({ type: "delta", text: "- 你好\n\n```js\n" });
          },
        }) as unknown as ReadableStream<Uint8Array>,
      );
    }),
  );
  render(<Chat />);
  await screen.findByText("手册");
  const input = screen.getByLabelText("输入消息");
  fireEvent.change(input, { target: { value: "测试" } });
  fireEvent.compositionStart(input);
  fireEvent.keyDown(input, { key: "Enter" });
  fireEvent.compositionEnd(input);
  fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
  expect(document.querySelector("article")).toBeNull();
  fireEvent.keyDown(input, { key: "Enter" });
  await screen.findByText("你好");
  fireEvent.click(screen.getByLabelText("停止回复"));
  fireEvent.click(await screen.findByText("重试"));
  await waitFor(() => expect(attempts).toBe(2));
  emit({ type: "delta", text: "print(42)\n```" });
  emit({ type: "done", messageId: "result" });
  writer.close();
  expect((await screen.findByText("print(42)")).closest("code")?.tagName).toBe(
    "CODE",
  );
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  fireEvent.click(screen.getByText("手册"));
  expect((await screen.findByText("历史回复")).tagName).toBe("STRONG");
});

it("历史遗留 pending 回复点击停止后显示已停止并可重试", async () => {
  const calls: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options?: RequestInit) => {
      calls.push(`${options?.method || "GET"} ${path}`);
      if (path === "/api/agent") return Response.json({ name: "support" });
      if (path === "/api/sessions")
        return Response.json([
          { id: "s1", title: "遗留", updated_at: new Date().toISOString() },
        ]);
      if (path === "/api/sessions/s1/messages")
        return Response.json([
          {
            id: "u1",
            request_id: "r1",
            role: "user",
            content: "问题",
            status: "done",
          },
          {
            id: "r1-reply",
            request_id: "r1",
            role: "assistant",
            content: "",
            status: "pending",
          },
        ]);
      if (path.includes("/interrupt"))
        return Response.json({ interrupted: true });
      throw new Error(`unexpected ${path}`);
    }),
  );
  localStorage.setItem("agent-session", "s1");
  render(<Chat />);
  fireEvent.click(await screen.findByLabelText("停止回复"));
  await new Promise((r) => setTimeout(r, 100));
  expect(calls).toContain("POST /api/sessions/s1/interrupt?request_id=r1");
  expect(await screen.findByText("已停止")).toBeTruthy();
  expect(screen.getByText("重试")).toBeTruthy();
  expect(screen.queryByText("正在回复")).toBeNull();
  expect(screen.queryByLabelText("停止回复")).toBeNull();
});

it("助手 Markdown 中的原始 HTML、脚本、远程图片和非 http 链接保持惰性", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => {
      if (path === "/api/agent") return Response.json({ name: "support" });
      if (path === "/api/sessions")
        return Response.json([
          { id: "s1", title: "惰性", updated_at: new Date().toISOString() },
        ]);
      if (path === "/api/sessions/s1/messages")
        return Response.json([
          {
            id: "a1",
            role: "assistant",
            status: "done",
            content:
              '<script>window.hacked=1</script>\n\n<b onclick="x()">粗体</b> <img src=x onerror="y()">\n\n[好](https://a.example/) [坏](javascript:alert(1)) ![图](https://t.example/p.png)',
          },
        ]);
      throw new Error(`unexpected ${path}`);
    }),
  );
  localStorage.setItem("agent-session", "s1");
  render(<Chat />);
  // The conversation remounts when the session changes, so query it again.
  await waitFor(() =>
    expect(screen.getByRole("log").textContent).toContain("<script>"),
  );
  const log = screen.getByRole("log");
  expect(log.textContent).toContain('<b onclick="x()">');
  expect(log.querySelector("script, b, img, iframe")).toBeNull();
  expect((window as unknown as { hacked?: number }).hacked).toBeUndefined();
  const links = [...log.querySelectorAll("a")];
  expect(links.map((a) => a.getAttribute("href"))).toEqual([
    "https://a.example/",
  ]);
  expect(log.textContent).toContain("坏");
  expect(log.textContent).toContain("图");
});

it("距底小于 48px 才跟随新内容，48px 及以上显示回到最新消息", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string) => {
      if (path === "/api/agent") return Response.json({ name: "support" });
      if (path === "/api/sessions")
        return Response.json([
          { id: "s1", title: "滚动", updated_at: new Date().toISOString() },
        ]);
      if (path === "/api/sessions/s1/messages")
        return Response.json([
          { id: "a1", role: "assistant", status: "done", content: "长回复" },
        ]);
      throw new Error(`unexpected ${path}`);
    }),
  );
  localStorage.setItem("agent-session", "s1");
  const { container } = render(<Chat />);
  await screen.findByText("长回复");
  const box = container.querySelector(".scroll") as HTMLElement;
  let top = 0;
  Object.defineProperties(box, {
    scrollHeight: { configurable: true, value: 1000 },
    clientHeight: { configurable: true, value: 500 },
    scrollTop: {
      configurable: true,
      get: () => top,
      set: (value: number) => (top = value),
    },
  });
  const jump = () => screen.queryByLabelText("回到最新消息");
  // distance from the bottom = 1000 - top - 500
  for (const [scrollTop, shown] of [
    [500, false], // 0px
    [453, false], // 47px: still following
    [452, true], // 48px: no longer following
    [430, true], // 70px: the stock 70px threshold would hide the button here
    [453, false], // back within 47px
  ] as const) {
    top = scrollTop;
    fireEvent.scroll(box);
    await waitFor(() => expect(!!jump()).toBe(shown));
  }
  // Not following: re-rendering must not drag the reader to the bottom.
  top = 430;
  fireEvent.scroll(box);
  await waitFor(() => expect(jump()).toBeTruthy());
  fireEvent.change(screen.getByLabelText("输入消息"), {
    target: { value: "x" },
  });
  expect(top).toBe(430);
  // The button returns to the bottom and resumes following.
  fireEvent.click(jump()!);
  expect(top).toBe(1000);
  await waitFor(() => expect(jump()).toBeNull());
});
