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

// jsdom has no ResizeObserver, which Radix Switch uses inside a form.
globalThis.ResizeObserver ??= class {
  observe() {}
  unobserve() {}
  disconnect() {}
};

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

// --- AB-12: 知识库检索开关（按请求 use_rag） ---
type Agent = () => Response | Promise<Response>;
function ragServer(agent: Agent) {
  const bodies: Record<string, unknown>[] = [];
  const gates: (() => void)[] = [];
  let sessions = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options?: RequestInit) => {
      if (path === "/api/agent") return agent();
      if (path === "/api/sessions")
        return Response.json(
          options?.method
            ? { id: "new" + ++sessions }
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
          { id: "past", role: "assistant", content: "历史", status: "done" },
        ]);
      if (path.endsWith("/reply")) {
        bodies.push(JSON.parse(options!.body as string));
        // A "hold" text keeps the stream open until the test releases it.
        if (String(bodies.at(-1)!.text).startsWith("hold"))
          await new Promise<void>((resolve) => gates.push(resolve));
        return new Response(
          '{"type":"delta","text":"好"}\n{"type":"done","messageId":"m' +
            bodies.length +
            '"}\n',
        );
      }
      throw new Error(`unexpected ${path}`);
    }),
  );
  return { bodies, gates };
}
const rag = (value?: unknown) => () =>
  Response.json(value === undefined ? { name: "support" } : value);
const sw = () => screen.queryByRole("switch", { name: "知识库检索" });
async function ask(text: string, bodies: unknown[]) {
  const before = bodies.length;
  const input = screen.getByLabelText("输入消息");
  fireEvent.change(input, { target: { value: text } });
  fireEvent.keyDown(input, { key: "Enter" });
  await waitFor(() => expect(bodies.length).toBe(before + 1));
}
async function settled(text = "好") {
  await waitFor(() => expect(screen.queryByLabelText("停止回复")).toBeNull());
  await screen.findAllByText(text);
}

it("能力为 rag:true 时显示默认关的开关，请求显式带 use_rag，切换后为 true", async () => {
  const { bodies } = ragServer(rag({ name: "support", rag: true }));
  render(<Chat />);
  await screen.findByText("手册");
  const toggle = await screen.findByRole("switch", { name: "知识库检索" });
  expect(toggle.getAttribute("aria-checked")).toBe("false");
  await ask("问一", bodies);
  expect(bodies[0]).toMatchObject({ text: "问一", use_rag: false });
  await settled();
  // 点击文字也能切换
  fireEvent.click(screen.getByText("知识库检索"));
  expect(sw()!.getAttribute("aria-checked")).toBe("true");
  // 切换不能把焦点交给 Radix 的隐藏复选框（那会让键盘无法再次切换）
  expect(document.activeElement?.tagName).not.toBe("INPUT");
  sw()!.focus();
  fireEvent.click(sw()!);
  fireEvent.click(sw()!);
  expect(document.activeElement).toBe(sw());
  await ask("问二", bodies);
  expect(bodies[1]).toMatchObject({ text: "问二", use_rag: true });
  await settled();
  // 再切回关
  fireEvent.click(sw()!);
  expect(sw()!.getAttribute("aria-checked")).toBe("false");
});

it("开关位于发送按钮左侧的工具栏内，可访问名为知识库检索", async () => {
  ragServer(rag({ name: "support", rag: true }));
  render(<Chat />);
  const toggle = await screen.findByRole("switch", { name: "知识库检索" });
  const send = screen.getByLabelText("发送");
  const hint = document.querySelector(".hint")!;
  const footer = hint.parentElement!;
  expect(footer.contains(toggle) && footer.contains(send)).toBe(true);
  expect(toggle.compareDocumentPosition(send)).toBe(
    Node.DOCUMENT_POSITION_FOLLOWING,
  );
  expect(toggle.getAttribute("type")).toBe("button");
  expect(screen.getByText("Enter 发送 · Shift + Enter 换行")).toBeTruthy();
});

it("刷新重载、切换会话、新建会话后开关回到关", async () => {
  const { bodies } = ragServer(rag({ name: "support", rag: true }));
  const first = render(<Chat />);
  await screen.findByText("手册");
  fireEvent.click(await screen.findByRole("switch", { name: "知识库检索" }));
  expect(sw()!.getAttribute("aria-checked")).toBe("true");
  // 刷新页面：重新挂载
  first.unmount();
  localStorage.clear();
  render(<Chat />);
  await screen.findByText("手册");
  await screen.findByRole("switch", { name: "知识库检索" });
  expect(sw()!.getAttribute("aria-checked")).toBe("false");
  // 切换会话
  fireEvent.click(sw()!);
  fireEvent.click(screen.getByText("手册"));
  await screen.findByText("历史");
  expect(sw()!.getAttribute("aria-checked")).toBe("false");
  // 新建会话
  fireEvent.click(sw()!);
  expect(sw()!.getAttribute("aria-checked")).toBe("true");
  fireEvent.click(screen.getAllByText("新建对话")[0]);
  await waitFor(() => expect(sw()!.getAttribute("aria-checked")).toBe("false"));
  await ask("新会话问题", bodies);
  expect(bodies[0]).toMatchObject({ use_rag: false });
});

it("首次发送自动建会话时保留本次选择，且不写入 localStorage", async () => {
  const { bodies } = ragServer(rag({ name: "support", rag: true }));
  render(<Chat />);
  fireEvent.click(await screen.findByRole("switch", { name: "知识库检索" }));
  await ask("先开后发", bodies);
  expect(bodies[0]).toMatchObject({ use_rag: true });
  await settled();
  expect(sw()!.getAttribute("aria-checked")).toBe("true");
  expect(JSON.stringify({ ...localStorage })).not.toMatch(/rag|知识库/i);
});

it("生成中切换开关不影响进行中的请求，只对下一次发送生效", async () => {
  const { bodies, gates } = ragServer(rag({ name: "support", rag: true }));
  render(<Chat />);
  const toggle = await screen.findByRole("switch", { name: "知识库检索" });
  await ask("hold 一", bodies);
  expect(bodies[0]).toMatchObject({ use_rag: false });
  fireEvent.click(toggle);
  expect(sw()!.getAttribute("aria-checked")).toBe("true");
  expect(bodies).toHaveLength(1);
  gates[0]();
  await settled();
  await ask("下一问", bodies);
  expect(bodies[1]).toMatchObject({ use_rag: true });
});

it("重试带当前开关选择和新的 request_id", async () => {
  const bodies: Record<string, unknown>[] = [];
  let attempt = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (path: string, options?: RequestInit) => {
      if (path === "/api/agent")
        return Response.json({ name: "support", rag: true });
      if (path === "/api/sessions")
        return Response.json(options?.method ? { id: "s" } : []);
      bodies.push(JSON.parse(options!.body as string));
      return new Response(
        ++attempt === 1
          ? '{"type":"error","message":"模型失败"}\n'
          : '{"type":"done","messageId":"ok"}\n',
      );
    }),
  );
  render(<Chat />);
  fireEvent.click(await screen.findByRole("switch", { name: "知识库检索" }));
  await ask("会失败", bodies);
  fireEvent.click(await screen.findByText("重试"));
  fireEvent.click(sw()!);
  await waitFor(() => expect(bodies).toHaveLength(2));
  expect(bodies[0]).toMatchObject({ use_rag: true });
  expect(bodies[1]).toMatchObject({ text: "会失败", use_rag: true });
  expect(bodies[1].request_id).not.toBe(bodies[0].request_id);
});

it("rag:false 或缺少 rag 字段时没有开关，请求体不含 use_rag", async () => {
  for (const body of [{ name: "support", rag: false }, { name: "support" }]) {
    const { bodies } = ragServer(rag(body));
    render(<Chat />);
    await screen.findByText("手册");
    await screen.findByText(/support · /);
    expect(sw()).toBeNull();
    expect(screen.queryByRole("switch")).toBeNull();
    await ask("没有开关", bodies);
    expect("use_rag" in bodies[0]).toBe(false);
    cleanup();
    vi.unstubAllGlobals();
  }
});

it("能力探测未完成时禁止发送并提示检查中，完成后按 rag 渲染", async () => {
  let release!: () => void;
  const { bodies } = ragServer(
    () =>
      new Promise<Response>((resolve) => {
        release = () => resolve(Response.json({ name: "support", rag: true }));
      }),
  );
  render(<Chat />);
  await screen.findByText("手册");
  expect(screen.getByRole("status").textContent).toContain("正在检查");
  const input = screen.getByLabelText("输入消息");
  fireEvent.change(input, { target: { value: "太早" } });
  fireEvent.keyDown(input, { key: "Enter" });
  expect((screen.getByLabelText("发送") as HTMLButtonElement).disabled).toBe(
    true,
  );
  expect(
    (screen.getByText("现在是几点？").closest("button") as HTMLButtonElement)
      .disabled,
  ).toBe(true);
  fireEvent.click(screen.getByText("现在是几点？"));
  await new Promise((r) => setTimeout(r, 50));
  expect(bodies).toHaveLength(0);
  expect(sw()).toBeNull();
  release();
  await screen.findByRole("switch", { name: "知识库检索" });
  expect(screen.queryByRole("status")).toBeNull();
  await ask("太早", bodies);
  expect(bodies[0]).toMatchObject({ use_rag: false });
});

it("能力探测失败不发送、不显示开关并可重试，失败不缓存为 rag:false", async () => {
  const failures: Agent[] = [
    () => Response.json({ name: "support", rag: true }, { status: 500 }),
    () => {
      throw new TypeError("network");
    },
    () => new Response("不是 JSON", { status: 200 }),
    () => Response.json({ rag: true }),
  ];
  for (const fail of failures) {
    let broken = true;
    const { bodies } = ragServer(() =>
      broken ? fail() : Response.json({ name: "support", rag: true }),
    );
    render(<Chat />);
    await screen.findByText("手册");
    const alert = await screen.findByText(/无法确认知识库检索能力/);
    expect(alert.closest("[role=alert]")).toBeTruthy();
    expect(sw()).toBeNull();
    const input = screen.getByLabelText("输入消息");
    fireEvent.change(input, { target: { value: "失败时" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect((screen.getByLabelText("发送") as HTMLButtonElement).disabled).toBe(
      true,
    );
    await new Promise((r) => setTimeout(r, 30));
    expect(bodies).toHaveLength(0);
    // 重试仍失败：仍阻止发送
    fireEvent.click(screen.getByRole("button", { name: "重试检查" }));
    await screen.findByText(/无法确认知识库检索能力/);
    expect(bodies).toHaveLength(0);
    // 重试成功：按实际 rag=true 渲染并能正常发送
    broken = false;
    fireEvent.click(screen.getByRole("button", { name: "重试检查" }));
    await screen.findByRole("switch", { name: "知识库检索" });
    expect(screen.queryByText(/无法确认知识库检索能力/)).toBeNull();
    await ask("失败时", bodies);
    expect(bodies[0]).toMatchObject({ text: "失败时", use_rag: false });
    cleanup();
    vi.unstubAllGlobals();
  }
});

it("离线预览返回字符串名称时按无能力处理", async () => {
  vi.resetModules();
  vi.doMock("./api", async (original) => ({
    ...(await original<typeof import("./api")>()),
    agentName: async () => "support",
    sessions: async () => [],
  }));
  const { default: Preview } = await import("./Chat");
  render(<Preview />);
  await screen.findByText(/support · /);
  expect(screen.queryByRole("switch")).toBeNull();
  vi.doUnmock("./api");
});
