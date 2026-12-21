import { it, expect } from "vitest";
import { decode } from "./api";

async function collect(raw: string) {
  const bytes = new TextEncoder().encode(raw);
  const at = bytes.indexOf(0xe4) + 1;
  const stream = new ReadableStream({
    start(c) {
      c.enqueue(bytes.slice(0, at));
      c.enqueue(bytes.slice(at));
      c.close();
    },
  });
  const events = [];
  for await (const event of decode(stream)) events.push(event);
  return events;
}
it("跨包中文和同包多行", async () => {
  const events = [
    { type: "delta", text: "你好" },
    { type: "delta", text: "!" },
    { type: "done", messageId: "1" },
  ];
  expect(
    await collect(events.map((e) => JSON.stringify(e)).join("\n")),
  ).toEqual(events);
});
it("错误和中断", async () => {
  for (const e of [{ type: "error", message: "出错" }, { type: "interrupted" }])
    expect(await collect(JSON.stringify(e) + "\n")).toEqual([e]);
});
it("拒绝重复终态、缺失终态和错误字段", async () => {
  for (const raw of [
    '{"type":"interrupted"}\n{"type":"interrupted"}',
    "",
    '{"type":"done"}',
  ])
    await expect(collect(raw)).rejects.toThrow();
});

import { vi, afterEach } from "vitest";
import { reply, agentName } from "./api";

afterEach(() => vi.unstubAllGlobals());
async function sentBody(...extra: [boolean?]) {
  const fetcher = vi.fn(
    async (_path: string, _options?: RequestInit) =>
      new Response('{"type":"done","messageId":"1"}\n'),
  );
  vi.stubGlobal("fetch", fetcher);
  for await (const _ of reply("sid", "rid", "你好", ...extra));
  const [path, options] = fetcher.mock.calls[0];
  expect(path).toBe("/api/sessions/sid/reply");
  return JSON.parse(options!.body as string);
}
it("reply 传 use_rag 时请求体含布尔值，未传时不含该键", async () => {
  expect(await sentBody(true)).toEqual({
    request_id: "rid",
    text: "你好",
    use_rag: true,
  });
  expect(await sentBody(false)).toEqual({
    request_id: "rid",
    text: "你好",
    use_rag: false,
  });
  const none = await sentBody();
  expect(none).toEqual({ request_id: "rid", text: "你好" });
  expect("use_rag" in none).toBe(false);
});
it("agentName 读取 name 与严格布尔 rag，缺字段按无能力，失败则抛错", async () => {
  const answer = (body: unknown, init?: ResponseInit) =>
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => Response.json(body, init)),
    );
  answer({ name: "support", rag: true });
  expect(await agentName()).toEqual({ name: "support", rag: true });
  answer({ name: "support", rag: false });
  expect(await agentName()).toEqual({ name: "support", rag: false });
  answer({ name: "support" });
  expect(await agentName()).toEqual({ name: "support", rag: false });
  answer({ name: "support", rag: "yes" });
  expect(await agentName()).toEqual({ name: "support", rag: false });
  answer({ name: "support", rag: true }, { status: 503 });
  await expect(agentName()).rejects.toThrow();
  answer({ rag: true });
  await expect(agentName()).rejects.toThrow();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response("<html>")),
  );
  await expect(agentName()).rejects.toThrow();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => {
      throw new TypeError("network");
    }),
  );
  await expect(agentName()).rejects.toThrow();
});
