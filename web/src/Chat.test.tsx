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
  expect((await screen.findByText("print(42)")).tagName).toBe("CODE");
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  fireEvent.click(screen.getByText("手册"));
  expect((await screen.findByText("历史回复")).tagName).toBe("STRONG");
});
