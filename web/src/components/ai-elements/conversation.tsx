import { useRef, useState, useLayoutEffect, type ReactNode } from "react";
import { ArrowDown } from "lucide-react";
import { marked, type Token } from "marked";
import { IconButton } from "../ui/controls";

// Build React nodes from tokens. Raw HTML and remote media stay inert.
function render(tokens: Token[]): ReactNode {
  return tokens.map((t, i) => {
    const child = () =>
      "tokens" in t && t.tokens
        ? render(t.tokens)
        : "text" in t
          ? t.text
          : t.raw;
    switch (t.type) {
      case "space":
        return null;
      case "heading":
        return <h3 key={i}>{child()}</h3>;
      case "paragraph":
        return <p key={i}>{child()}</p>;
      case "code":
        return (
          <pre key={i}>
            <code>{t.text}</code>
          </pre>
        );
      case "codespan":
        return <code key={i}>{t.text}</code>;
      case "strong":
        return <strong key={i}>{child()}</strong>;
      case "em":
        return <em key={i}>{child()}</em>;
      case "br":
        return <br key={i} />;
      case "blockquote":
        return <blockquote key={i}>{child()}</blockquote>;
      case "list": {
        const Tag = t.ordered ? "ol" : "ul";
        return (
          <Tag key={i}>
            {t.items.map((item: { tokens: Token[] }, j: number) => (
              <li key={j}>{render(item.tokens)}</li>
            ))}
          </Tag>
        );
      }
      case "link":
        return /^https?:\/\//i.test(t.href) ? (
          <a key={i} href={t.href} rel="noreferrer" target="_blank">
            {child()}
          </a>
        ) : (
          child()
        );
      case "text":
        return child();
      default:
        return t.raw;
    }
  });
}
export function MessageResponse({ children }: { children: string }) {
  return <div className="markdown">{render(marked.lexer(children))}</div>;
}

export function Conversation({ children }: { children: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [up, setUp] = useState(false);
  useLayoutEffect(() => {
    if (follow.current && box.current)
      box.current.scrollTop = box.current.scrollHeight;
  }, [children]);
  return (
    <div className="conversation">
      <div
        role="log"
        className="scroll"
        ref={box}
        onScroll={(e) => {
          const el = e.currentTarget;
          follow.current =
            el.scrollHeight - el.scrollTop - el.clientHeight < 48;
          setUp(!follow.current);
        }}
      >
        <div className="thread">{children}</div>
      </div>
      {up && (
        <IconButton
          className="down"
          label="回到最新消息"
          onClick={() => {
            if (box.current) box.current.scrollTop = box.current.scrollHeight;
          }}
        >
          <ArrowDown />
        </IconButton>
      )}
    </div>
  );
}
