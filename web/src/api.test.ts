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
