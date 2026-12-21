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
import { defaultRehypePlugins, type Components } from "streamdown";
import * as api from "./api";
import {
  Conversation,
  ConversationContent,
  ConversationScrollButton,
} from "./components/ai-elements/conversation";
import {
  Message,
  MessageContent,
  MessageResponse,
} from "./components/ai-elements/message";
import {
  PromptInput,
  PromptInputBody,
  PromptInputFooter,
  PromptInputSubmit,
  PromptInputTextarea,
} from "./components/ai-elements/prompt-input";
import { HistorySheet } from "./components/history-sheet";
import { Button } from "./components/ui/button";
import { Input } from "./components/ui/input";
import { ScrollArea } from "./components/ui/scroll-area";
import { Switch } from "./components/ui/switch";
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from "./components/ui/tooltip";

// Assistant Markdown stays inert, like the previous renderer: Streamdown's
// default `raw` rehype plugin is left out so HTML is shown as text, links keep
// only http(s) targets, remote images show their alt text, and bold stays a
// real <strong> (Streamdown renders a styled <span>).
const rehypePlugins = Object.entries(defaultRehypePlugins)
  .filter(([name]) => name !== "raw")
  .map(([, plugin]) => plugin);
const markdown: Components = {
  img: ({ alt }) => <>{alt}</>,
  a: ({ node: _node, href, children }) =>
    href && /^https?:\/\//i.test(href) ? (
      <a href={href} rel="noreferrer" target="_blank">
        {children}
      </a>
    ) : (
      <>{children}</>
    ),
  strong: ({ node: _node, ...props }) => (
    <strong className="font-semibold" {...props} />
  ),
};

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
  // Capability probe of GET /api/agent. A failed probe is never cached as
  // `rag: false`: it blocks sending until a retry succeeds.
  const [probe, setProbe] = useState<"checking" | "ready" | "failed">(
    "checking",
  );
  const [ragReady, setRagReady] = useState(false);
  // Per-turn "知识库检索" switch: memory only, off after refresh, session
  // switch and new conversation.
  const [useRag, setUseRag] = useState(false);
  const [online, setOnline] = useState(false);
  const [creating, setCreating] = useState(false);
  const [loading, setLoading] = useState(false);
  const selection = useRef(0);
  const probing = useRef(0);
  const composing = useRef(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const busy = useRef(new Set<string>());
  const messages = threads[active] || [];
  // The textarea stays uncontrolled (PromptInput resets the form after submit);
  // `draft` only mirrors it for the send button state.
  function resetDraft(text = "") {
    if (input.current) input.current.value = text;
    setDraft(text);
  }
  const pending =
    messages.at(-1)?.status === "pending" ? messages.at(-1) : undefined;

  async function select(id: string, refresh = false) {
    const ticket = ++selection.current;
    setActive(id);
    if (!refresh) setUseRag(false);
    resetDraft();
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
  function check() {
    const ticket = ++probing.current;
    setProbe("checking");
    api
      .agentName()
      .then((info) => {
        if (ticket !== probing.current) return;
        // The offline preview build answers with a plain name: no capability.
        const known =
          typeof info === "string" ? { name: info, rag: false } : info;
        setAgent(known.name);
        setRagReady(known.rag === true);
        setProbe("ready");
      })
      .catch(() => {
        if (ticket === probing.current) setProbe("failed");
      });
  }
  useEffect(() => {
    let live = true;
    check();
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
      probing.current++;
    };
  }, []);
  async function send(raw: string) {
    const text = raw.trim();
    if (
      probe !== "ready" ||
      !text ||
      pending ||
      creating ||
      loading ||
      busy.current.has(active)
    )
      return;
    // Lock this turn's choice before any await (session creation below).
    const use_rag = ragReady ? useRag : undefined;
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
        if (input.current && !input.current.value) resetDraft(text);
        return;
      } finally {
        setCreating(false);
      }
    }
    busy.current.add(id);
    setOnline(true);
    resetDraft();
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
      for await (const event of api.reply(id, rid, text, use_rag)) {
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
      if (!result.interrupted) await select(active, true);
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
      <aside className="side">
        <div className="brand">
          <span className="mark">
            <Layers />
          </span>
          agent基座
        </div>
        <Button
          className="new"
          onClick={() => {
            void select("");
            close();
            input.current?.focus();
          }}
        >
          <SquarePen />
          新建对话
        </Button>
        <label className="search">
          <Search />
          <Input
            placeholder="搜索历史会话"
            aria-label="搜索历史会话"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
        <ScrollArea className="history">
          <nav>
            {filtered.map((s, i) => (
              <div key={s.id}>
                {(!i ||
                  day(s.updated_at) !== day(filtered[i - 1].updated_at)) && (
                  <h4>{day(s.updated_at)}</h4>
                )}
                <Button
                  variant="ghost"
                  className={s.id === active ? "item selected" : "item"}
                  onClick={() => {
                    void select(s.id);
                    close();
                  }}
                >
                  <MessageSquare />
                  <span>{s.title}</span>
                </Button>
              </div>
            ))}
            {!filtered.length && (
              <p>{query ? "没有匹配的会话" : "暂无历史会话"}</p>
            )}
          </nav>
        </ScrollArea>
        <footer className="side-foot">
          <i className={online ? "online" : ""} />
          {online ? "服务已连接" : "等待连接"}
        </footer>
      </aside>
    );
  }
  const blocked =
    probe !== "ready" ||
    !draft.trim() ||
    !!pending ||
    creating ||
    loading ||
    busy.current.has(active);
  return (
    <div className="shell">
      <div className="desktop">{sidebar()}</div>
      <main className="main">
        <header className="top">
          <HistorySheet render={sidebar} />
          <b>{sessions.find((s) => s.id === active)?.title || "新对话"}</b>
          <span>
            {agent} · {online ? "已连接" : "未连接"}
          </span>
        </header>
        <Conversation key={active} className="conversation">
          <ConversationContent className="thread" scrollClassName="scroll">
            {loading ? (
              <LoaderCircle className="spin" />
            ) : !messages.length ? (
              <section className="welcome">
                <span className="mark">
                  <Layers />
                </span>
                <h1>今天想聊点什么？</h1>
                <p>向助手提问，或继续之前的对话。</p>
                <Button
                  variant="outline"
                  className="suggest"
                  onClick={() => void send("现在是几点？")}
                  disabled={probe !== "ready"}
                >
                  <Clock3 />
                  现在是几点？
                  <ArrowUpRight />
                </Button>
              </section>
            ) : (
              messages.map((m, i) => (
                <article key={m.id} className={"turn " + m.role}>
                  {m.role === "user" ? (
                    <Message from="user" className="max-w-[85%]">
                      <MessageContent className="text-[15px] whitespace-pre-wrap group-[.is-user]:rounded-[18px_18px_5px_18px] group-[.is-user]:px-[17px] group-[.is-user]:py-[10px]">
                        {m.content}
                      </MessageContent>
                    </Message>
                  ) : (
                    <Message from="assistant" className="max-w-full">
                      <div className="by">
                        <Layers />
                        助手
                      </div>
                      <MessageContent className="reply w-full">
                        <MessageResponse
                          controls={false}
                          isAnimating={m.status === "pending"}
                          linkSafety={{ enabled: false }}
                          rehypePlugins={rehypePlugins}
                          components={markdown}
                        >
                          {m.content}
                        </MessageResponse>
                      </MessageContent>
                      {m.status === "pending" && (
                        <small className="state">
                          <LoaderCircle className="spin" />
                          正在回复
                        </small>
                      )}
                      {(m.status === "error" || m.status === "interrupted") && (
                        <small className="state">
                          {m.status === "error"
                            ? m.error || "回复失败"
                            : "已停止"}
                          <Button
                            variant="ghost"
                            className="retry"
                            onClick={() =>
                              void send(messages[i - 1]?.content || "")
                            }
                            disabled={!!pending || probe !== "ready"}
                          >
                            <RefreshCw />
                            重试
                          </Button>
                        </small>
                      )}
                    </Message>
                  )}
                </article>
              ))
            )}
          </ConversationContent>
          <ConversationScrollButton
            className="down"
            aria-label="回到最新消息"
          />
        </Conversation>
        <div className="dock">
          {notice && <p role="alert">{notice}</p>}
          {probe === "checking" && (
            <p className="probe" role="status">
              <LoaderCircle className="spin" />
              正在检查知识库检索能力…
            </p>
          )}
          {probe === "failed" && (
            <p className="probe failed" role="alert">
              无法确认知识库检索能力，暂不能发送。
              <Button variant="ghost" onClick={check}>
                <RefreshCw />
                重试检查
              </Button>
            </p>
          )}
          <PromptInput maxFiles={0} onSubmit={({ text }) => void send(text)}>
            <PromptInputBody>
              <PromptInputTextarea
                ref={input}
                rows={2}
                placeholder="输入消息…"
                aria-label="输入消息"
                maxLength={64000}
                onChange={(e) => setDraft(e.target.value)}
                onCompositionStartCapture={() => (composing.current = true)}
                onCompositionEndCapture={() => (composing.current = false)}
                onKeyDown={(e) => {
                  if (e.key !== "Enter" || e.shiftKey) return;
                  if (e.nativeEvent.keyCode === 229) e.preventDefault();
                  else if (
                    !composing.current &&
                    !e.nativeEvent.isComposing &&
                    blocked
                  )
                    e.preventDefault();
                }}
              />
            </PromptInputBody>
            <PromptInputFooter>
              <small className="hint">Enter 发送 · Shift + Enter 换行</small>
              <div className="tools">
                {probe === "ready" && ragReady && (
                  /* Radix Switch dispatches a click on its hidden checkbox after every
                    toggle, and the footer (InputGroupAddon) answers any non-button
                    click by focusing the group's first <input>: the hidden one.
                    Stop clicks here so focus stays on the switch. */
                  <div className="rag" onClick={(e) => e.stopPropagation()}>
                    {/* PromptInput resets its <form> after each send and Radix Switch
                        resets its state with the form it sits in. Pointing `form`
                        at no form keeps the choice across sends (it is a UI
                        state, not a form field). */}
                    <Switch
                      id="rag-switch"
                      form="rag-switch-no-form"
                      checked={useRag}
                      onCheckedChange={setUseRag}
                    />
                    <label htmlFor="rag-switch">知识库检索</label>
                  </div>
                )}
                <TooltipProvider delayDuration={450}>
                  <Tooltip>
                    <TooltipTrigger asChild>
                      <PromptInputSubmit
                        className="send"
                        status={pending ? "streaming" : "ready"}
                        onStop={() => void stop()}
                        aria-label={pending ? "停止回复" : "发送"}
                        disabled={
                          !pending &&
                          (probe !== "ready" ||
                            creating ||
                            loading ||
                            !draft.trim())
                        }
                      >
                        {pending ? <Square /> : <Send />}
                      </PromptInputSubmit>
                    </TooltipTrigger>
                    <TooltipContent sideOffset={6}>
                      {pending ? "停止回复" : "发送"}
                    </TooltipContent>
                  </Tooltip>
                </TooltipProvider>
              </div>
            </PromptInputFooter>
          </PromptInput>
        </div>
      </main>
    </div>
  );
}
