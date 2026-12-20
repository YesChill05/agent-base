"use client";

import { Button } from "../ui/button";
import { cn } from "../../lib/utils";
import type { UIMessage } from "ai";
import { ArrowDownIcon, DownloadIcon } from "lucide-react";
import type { ComponentProps, RefObject } from "react";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";

// DESIGN §5: follow new content only when less than 48px from the bottom.
// The stock `use-stick-to-bottom` hook hard-codes 70px, so the follow logic
// lives here instead and keeps the same component API.
const FOLLOW_DISTANCE_PX = 48;

interface ConversationContextValue {
  isAtBottom: boolean;
  scrollRef: RefObject<HTMLDivElement | null>;
  follow: RefObject<boolean>;
  setIsAtBottom: (value: boolean) => void;
  scrollToBottom: () => void;
}

const ConversationContext = createContext<ConversationContextValue | null>(
  null
);

export const useConversationContext = () => {
  const context = useContext(ConversationContext);
  if (!context) {
    throw new Error("Conversation components must be used within Conversation");
  }
  return context;
};

export type ConversationProps = ComponentProps<"div">;

export const Conversation = ({ className, ...props }: ConversationProps) => {
  const scrollRef = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const [isAtBottom, setIsAtBottom] = useState(true);

  const scrollToBottom = useCallback(() => {
    follow.current = true;
    setIsAtBottom(true);
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, []);

  const value = useMemo(
    () => ({ follow, isAtBottom, scrollRef, scrollToBottom, setIsAtBottom }),
    [isAtBottom, scrollToBottom]
  );

  return (
    <ConversationContext.Provider value={value}>
      <div
        className={cn("relative flex-1 overflow-y-hidden", className)}
        role="log"
        {...props}
      />
    </ConversationContext.Provider>
  );
};

export type ConversationContentProps = ComponentProps<"div"> & {
  scrollClassName?: string;
};

export const ConversationContent = ({
  className,
  scrollClassName,
  children,
  ...props
}: ConversationContentProps) => {
  const { scrollRef, follow, setIsAtBottom } = useConversationContext();
  const contentRef = useRef<HTMLDivElement>(null);

  const stickToBottom = useCallback(() => {
    const el = scrollRef.current;
    if (follow.current && el) el.scrollTop = el.scrollHeight;
  }, [follow, scrollRef]);

  // Follow new content (streamed text, new messages) while at the bottom.
  useLayoutEffect(stickToBottom, [children, stickToBottom]);

  // Content can also grow after React commits (async Markdown rendering).
  useEffect(() => {
    const content = contentRef.current;
    if (!content || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(stickToBottom);
    observer.observe(content);
    return () => observer.disconnect();
  }, [stickToBottom]);

  return (
    <div
      className={cn("h-full w-full overflow-auto", scrollClassName)}
      onScroll={(event) => {
        const el = event.currentTarget;
        follow.current =
          el.scrollHeight - el.scrollTop - el.clientHeight <
          FOLLOW_DISTANCE_PX;
        setIsAtBottom(follow.current);
      }}
      ref={scrollRef}
    >
      <div
        className={cn("flex flex-col gap-8 p-4", className)}
        ref={contentRef}
        {...props}
      >
        {children}
      </div>
    </div>
  );
};

export type ConversationEmptyStateProps = ComponentProps<"div"> & {
  title?: string;
  description?: string;
  icon?: React.ReactNode;
};

export const ConversationEmptyState = ({
  className,
  title = "No messages yet",
  description = "Start a conversation to see messages here",
  icon,
  children,
  ...props
}: ConversationEmptyStateProps) => (
  <div
    className={cn(
      "flex size-full flex-col items-center justify-center gap-3 p-8 text-center",
      className
    )}
    {...props}
  >
    {children ?? (
      <>
        {icon && <div className="text-muted-foreground">{icon}</div>}
        <div className="space-y-1">
          <h3 className="font-medium text-sm">{title}</h3>
          {description && (
            <p className="text-muted-foreground text-sm">{description}</p>
          )}
        </div>
      </>
    )}
  </div>
);

export type ConversationScrollButtonProps = ComponentProps<typeof Button>;

export const ConversationScrollButton = ({
  className,
  ...props
}: ConversationScrollButtonProps) => {
  const { isAtBottom, scrollToBottom } = useConversationContext();

  return (
    !isAtBottom && (
      <Button
        className={cn(
          "absolute bottom-4 left-[50%] translate-x-[-50%] rounded-full dark:bg-background dark:hover:bg-muted",
          className
        )}
        onClick={scrollToBottom}
        size="icon"
        type="button"
        variant="outline"
        {...props}
      >
        <ArrowDownIcon className="size-4" />
      </Button>
    )
  );
};

const getMessageText = (message: UIMessage): string =>
  message.parts
    .filter((part) => part.type === "text")
    .map((part) => part.text)
    .join("");

export type ConversationDownloadProps = Omit<
  ComponentProps<typeof Button>,
  "onClick"
> & {
  messages: UIMessage[];
  filename?: string;
  formatMessage?: (message: UIMessage, index: number) => string;
};

const defaultFormatMessage = (message: UIMessage): string => {
  const roleLabel =
    message.role.charAt(0).toUpperCase() + message.role.slice(1);
  return `**${roleLabel}:** ${getMessageText(message)}`;
};

export const messagesToMarkdown = (
  messages: UIMessage[],
  formatMessage: (
    message: UIMessage,
    index: number
  ) => string = defaultFormatMessage
): string => messages.map((msg, i) => formatMessage(msg, i)).join("\n\n");

export const ConversationDownload = ({
  messages,
  filename = "conversation.md",
  formatMessage = defaultFormatMessage,
  className,
  children,
  ...props
}: ConversationDownloadProps) => {
  const handleDownload = useCallback(() => {
    const markdown = messagesToMarkdown(messages, formatMessage);
    const blob = new Blob([markdown], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }, [messages, filename, formatMessage]);

  return (
    <Button
      className={cn(
        "absolute top-4 right-4 rounded-full dark:bg-background dark:hover:bg-muted",
        className
      )}
      onClick={handleDownload}
      size="icon"
      type="button"
      variant="outline"
      {...props}
    >
      {children ?? <DownloadIcon className="size-4" />}
    </Button>
  );
};
