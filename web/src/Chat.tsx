"use client";
import { useState, useRef, useEffect } from "react";
import {
  Layers,
  Search,
  SquarePen,
  Send,
  Square,
  RefreshCw,
  LoaderCircle,
  MessageSquare,
  Clock3,
  ArrowUpRight,
} from "lucide-react";
import * as api from "./api";
import {
  Conversation,
  MessageResponse,
} from "./components/ai-elements/conversation";
import { HistorySheet, IconButton } from "./components/ui/controls";

function day(date: string) {
  const d = new Date(date),
    today = new Date(),
    yesterday = new Date();
  yesterday.setDate(today.getDate() - 1);
  return d.toDateString() === today.toDateString()
    ? "今天"
    : d.toDateString() === yesterday.toDateString()
      ? "昨天"
      : d.toLocaleDateString("zh-CN");
}

export default function Chat() {
  const [sessions, setSessions] = useState<api.Session[]>([]);
  const [active, setActive] = useState("");
  const [threads, setThreads] = useState<Record<string, api.Message[]>>({});
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const [notice, setNotice] = useState("");
  const [agent, setAgent] = useState("AgentScope");
  const [online, setOnline] = useState(false);
  const [creating, setCreating] = useState(false);
  const [loading, setLoading] = useState(false);
  const selection = useRef(0);
  const composing = useRef(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const busy = useRef(new Set<string>());
  const messages = threads[active] || [];
  const pending =
    messages.at(-1)?.status === "pending" ? messages.at(-1) : undefined;

  async function select(id: string) {
    const ticket = ++selection.current;
    setActive(id);
    setDraft("");
    setNotice("");
    if (id) localStorage.setItem("agent-session", id);
    else localStorage.removeItem("agent-session");
    if (!id || busy.current.has(id)) {
      setLoading(false);
      return;
    }
    setLoading(true);
    try {
      const rows = await api.history(id);
      if (ticket === selection.current)
        setThreads((old) => ({ ...old, [id]: rows }));
    } catch {
      if (ticket === selection.current) setNotice("无法加载历史，请刷新页面");
    } finally {
      if (ticket === selection.current) setLoading(false);
    }
  }
  useEffect(() => {
    let live = true;
    api
      .agentName()
      .then((name) => {
        if (live) setAgent(name);
      })
      .catch(() => {});
    api
      .sessions()
      .then((rows) => {
        if (!live) return;
        setOnline(true);
        setSessions(rows);
        const id = localStorage.getItem("agent-session");
        if (!selection.current && id && rows.some((s) => s.id === id))
          void select(id);
      })
      .catch(() => {
        if (live) setNotice("无法连接服务，请确认后端和数据库已启动");
      });
    return () => {
      live = false;
    };
  }, []);
  async function send(raw: string) {
    const text = raw.trim();
    if (!text || pending || creating || loading || busy.current.has(active))
      return;
    setNotice("");
    let id = active;
    if (!id) {
      setCreating(true);
      const ticket = ++selection.current;
      try {
        id = (await api.create()).id;
        if (ticket !== selection.current) return;
        setActive(id);
        localStorage.setItem("agent-session", id);
      } catch {
        setNotice("新建对话失败，请检查连接");
        return;
      } finally {
        setCreating(false);
      }
    }
    busy.current.add(id);
    setOnline(true);
    setDraft("");
    setSessions((old) => [
      {
        id,
        title: old.find((s) => s.id === id)?.title || text.slice(0, 48),
        updated_at: new Date().toISOString(),
      },
      ...old.filter((s) => s.id !== id),
    ]);
    const rid = crypto.randomUUID();
    const user: api.Message = {
      id: rid,
      request_id: rid,
      content: text,
      role: "user",
      status: "done",
    };
    setThreads((old) => ({
      ...old,
      [id]: [
        ...(old[id] || []),
        user,
        {
          ...user,
          id: rid + "-reply",
          role: "assistant",
          content: "",
          status: "pending",
        },
      ],
    }));
    function update(change: (m: api.Message) => api.Message) {
      setThreads((old) => ({
        ...old,
        [id]: old[id].map((m) =>
          m.role === "assistant" && m.request_id === rid ? change(m) : m,
        ),
      }));
    }
    try {
      for await (const event of api.reply(id, rid, text)) {
        switch (event.type) {
          case "delta":
            update((m) => ({ ...m, content: m.content + event.text }));
            break;
          case "done":
            update((m) => ({ ...m, id: event.messageId, status: "done" }));
            break;
          case "interrupted":
            update((m) => ({ ...m, status: "interrupted" }));
            break;
          case "error":
            update((m) => ({ ...m, status: "error", error: event.message }));
            break;
        }
      }
    } catch {
      update((m) => ({ ...m, status: "error", error: "连接已断开" }));
    } finally {
      busy.current.delete(id);
    }
  }
  async function stop() {
    if (!pending) return;
    try {
      const result = await api.interrupt(active, pending.request_id);
      if (!result.interrupted) await select(active);
      else if (!busy.current.has(active)) {
        const id = active;
        const rid = pending.request_id;
        setThreads((old) => ({
          ...old,
          [id]: (old[id] || []).map((m) =>
            m.role === "assistant" &&
            m.request_id === rid &&
            m.status === "pending"
              ? { ...m, status: "interrupted" }
              : m,
          ),
        }));
      }
    } catch {
      setNotice("停止失败，请检查网络");
    }
  }
  const filtered = sessions.filter((s) =>
    s.title.toLowerCase().includes(query.trim().toLowerCase()),
  );
  function sidebar(close = () => {}) {
    return (
      <aside>
        <div className="brand">
          <span className="mark">
            <Layers />
          </span>
          agent基座
        </div>
        <button
          className="new"
          onClick={() => {
            void select("");
            close();
            input.current?.focus();
          }}
        >
          <SquarePen />
          新建对话
        </button>
        <label className="search">
          <Search />
          <input
            placeholder="搜索历史会话"
            aria-label="搜索历史会话"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <nav>
          {filtered.map((s, i) => (
            <div key={s.id}>
              {(!i ||
                day(s.updated_at) !== day(filtered[i - 1].updated_at)) && (
                <h4>{day(s.updated_at)}</h4>
              )}
              <button
                className={s.id === active ? "selected" : ""}
                onClick={() => {
                  void select(s.id);
                  close();
                }}
              >
                <MessageSquare />
                <span>{s.title}</span>
              </button>
            </div>
          ))}
          {!filtered.length && (
            <p>{query ? "没有匹配的会话" : "暂无历史会话"}</p>
          )}
        </nav>
        <footer>
          <i className={online ? "online" : ""} />
          {online ? "服务已连接" : "等待连接"}
        </footer>
      </aside>
    );
  }
  return (
    <div className="shell">
      <div className="desktop">{sidebar()}</div>
      <main>
        <header>
          <HistorySheet render={sidebar} />
          <b>{sessions.find((s) => s.id === active)?.title || "新对话"}</b>
          <span>
            {agent} · {online ? "已连接" : "未连接"}
          </span>
        </header>
        <Conversation key={active}>
          {loading ? (
            <LoaderCircle className="spin" />
          ) : !messages.length ? (
            <section className="welcome">
              <span className="mark">
                <Layers />
              </span>
              <h1>今天想聊点什么？</h1>
              <p>向助手提问，或继续之前的对话。</p>
              <button onClick={() => void send("现在是几点？")}>
                <Clock3 />
                现在是几点？
                <ArrowUpRight />
              </button>
            </section>
          ) : (
            messages.map((m, i) => (
              <article key={m.id} className={m.role}>
                {m.role === "user" ? (
                  <p>{m.content}</p>
                ) : (
                  <>
                    <div className="by">
                      <Layers />
                      助手
                    </div>
                    <MessageResponse>{m.content}</MessageResponse>
                    {m.status === "pending" && (
                      <small>
                        <LoaderCircle className="spin" />
                        正在回复
                      </small>
                    )}
                    {(m.status === "error" || m.status === "interrupted") && (
                      <small>
                        {m.status === "error"
                          ? m.error || "回复失败"
                          : "已停止"}
                        <button
                          onClick={() =>
                            void send(messages[i - 1]?.content || "")
                          }
                          disabled={!!pending}
                        >
                          <RefreshCw />
                          重试
                        </button>
                      </small>
                    )}
                  </>
                )}
              </article>
            ))
          )}
        </Conversation>
        <div className="dock">
          {notice && <p role="alert">{notice}</p>}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void send(draft);
            }}
          >
            <textarea
              ref={input}
              rows={2}
              placeholder="输入消息…"
              aria-label="输入消息"
              maxLength={64000}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onCompositionStart={() => (composing.current = true)}
              onCompositionEnd={() => (composing.current = false)}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !composing.current &&
                  !e.nativeEvent.isComposing &&
                  e.nativeEvent.keyCode !== 229
                ) {
                  e.preventDefault();
                  void send(draft);
                }
              }}
            />
            <div>
              <small>Enter 发送 · Shift + Enter 换行</small>
              {pending ? (
                <IconButton className="send" label="停止回复" onClick={stop}>
                  <Square />
                </IconButton>
              ) : (
                <IconButton
                  className="send"
                  type="submit"
                  label="发送"
                  disabled={creating || loading || !draft.trim()}
                >
                  <Send />
                </IconButton>
              )}
            </div>
          </form>
        </div>
      </main>
    </div>
  );
}
