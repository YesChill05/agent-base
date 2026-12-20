import { Dialog, Tooltip as Tip } from "radix-ui";
import { PanelLeft, X } from "lucide-react";
import { useState, type ReactNode } from "react";

export function IconButton({
  label,
  children,
  ...rest
}: React.ComponentProps<"button"> & { label: string }) {
  return (
    <Tip.Provider delayDuration={450}>
      <Tip.Root>
        <Tip.Trigger asChild>
          <button type="button" aria-label={label} {...rest}>
            {children}
          </button>
        </Tip.Trigger>
        <Tip.Portal>
          <Tip.Content className="tip" sideOffset={6}>
            {label}
          </Tip.Content>
        </Tip.Portal>
      </Tip.Root>
    </Tip.Provider>
  );
}

export function HistorySheet({
  render,
}: {
  render: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger className="mobile" aria-label="打开历史">
        <PanelLeft />
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="shade" />
        <Dialog.Content className="sheet" aria-describedby={undefined}>
          <Dialog.Title className="sr-only">历史会话</Dialog.Title>
          <Dialog.Close aria-label="关闭历史" className="close">
            <X />
          </Dialog.Close>
          {render(() => setOpen(false))}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
