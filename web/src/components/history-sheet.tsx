import { PanelLeft, X } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "./ui/button";
import {
  Sheet,
  SheetClose,
  SheetContent,
  SheetTitle,
  SheetTrigger,
} from "./ui/sheet";

export function HistorySheet({
  render,
}: {
  render: (close: () => void) => ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger asChild>
        <Button
          variant="ghost"
          size="icon"
          className="mobile"
          aria-label="打开历史"
        >
          <PanelLeft />
        </Button>
      </SheetTrigger>
      <SheetContent
        side="left"
        className="sheet"
        showCloseButton={false}
        aria-describedby={undefined}
      >
        <SheetTitle className="sr-only">历史会话</SheetTitle>
        <SheetClose asChild>
          <Button
            variant="ghost"
            size="icon"
            aria-label="关闭历史"
            className="close"
          >
            <X />
          </Button>
        </SheetClose>
        {render(() => setOpen(false))}
      </SheetContent>
    </Sheet>
  );
}
