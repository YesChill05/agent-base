export type ReplyEvent =
  | { type: "delta"; text: string }
  | { type: "done"; messageId: string }
  | { type: "interrupted" }
  | { type: "error"; message: string };

export type Session = { id: string; title: string; updated_at: string };
export type Message = {
  id: string;
  request_id: string;
  role: "user" | "assistant";
  content: string;
  status: "pending" | "done" | "error" | "interrupted";
  error?: string;
};

async function request(path: string, body?: object) {
  const response = await fetch(
    "/api/sessions" + path,
    body
      ? {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : { cache: "no-store" },
  );
  if (!response.ok) throw Error("服务暂不可用");
  return response;
}
export const sessions = async (): Promise<Session[]> =>
  (await request("")).json();
export const create = async (): Promise<{ id: string }> =>
  (await request("", {})).json();
export const history = async (id: string): Promise<Message[]> =>
  (await request("/" + id + "/messages")).json();
export const interrupt = async (
  id: string,
  rid: string,
): Promise<{ interrupted: boolean }> =>
  (
    await request(
      "/" + id + "/interrupt?request_id=" + encodeURIComponent(rid),
      {},
    )
  ).json();

function parse(line: string): ReplyEvent {
  const e = JSON.parse(line);
  if (
    (e?.type === "delta" && typeof e.text === "string") ||
    (e?.type === "done" && typeof e.messageId === "string") ||
    (e?.type === "error" && typeof e.message === "string") ||
    e?.type === "interrupted"
  )
    return e;
  throw Error("无效事件");
}

export async function* decode(
  stream: ReadableStream<Uint8Array>,
): AsyncGenerator<ReplyEvent> {
  const reader = stream.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let buffer = "",
    terminal: ReplyEvent | undefined;
  try {
    while (true) {
      const { value, done } = await reader.read();
      const lines = (buffer + decoder.decode(value, { stream: !done })).split(
        "\n",
      );
      buffer = done ? "" : lines.pop()!;
      for (const line of lines) {
        if (!line.trim()) continue;
        if (terminal) throw Error("终态后出现事件");
        const e = parse(line);
        if (e.type === "delta") yield e;
        else terminal = e;
      }
      if (done) break;
    }
    if (!terminal) throw Error("连接意外中断");
    yield terminal;
  } finally {
    await reader.cancel();
  }
}
export async function* reply(
  id: string,
  request_id: string,
  text: string,
  use_rag?: boolean,
) {
  const r = await request("/" + id + "/reply", {
    request_id,
    text,
    ...(typeof use_rag === "boolean" ? { use_rag } : {}),
  });
  if (!r.body) throw Error("没有响应");
  yield* decode(r.body);
}
export type Agent = { name: string; rag: boolean };
// Reads the agent name and whether the server has a RAG configuration. Any
// failure (network error, timeout, non-2xx, unparsable body) rejects so the
// caller never mistakes a failed probe for `rag: false`. A missing or
// non-boolean `rag` in a valid response means "no capability".
export async function agentName(): Promise<Agent> {
  const response = await fetch("/api/agent", {
    cache: "no-store",
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) throw Error("服务暂不可用");
  const body = await response.json();
  if (typeof body?.name !== "string") throw Error("无效响应");
  return { name: body.name, rag: body.rag === true };
}
