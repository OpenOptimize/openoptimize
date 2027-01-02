import * as React from "react"
import { Dialog as DialogPrimitive } from "@base-ui/react/dialog"
import { cn } from "@/lib/utils"

import { Button } from "@/components/ui/button"
import { XIcon } from "lucide-react"

function Dialog({ ...props }: DialogPrimitive.Root.Props) {
  return <DialogPrimitive.Root data-slot="dialog" {...props} />
}

function DialogTrigger({ ...props }: DialogPrimitive.Trigger.Props) {
  return <DialogPrimitive.Trigger data-slot="dialog-trigger" {...props} />
}

function DialogPortal({ ...props }: DialogPrimitive.Portal.Props) {
  return <DialogPrimitive.Portal data-slot="dialog-portal" {...props} />
}

function DialogClose({ ...props }: DialogPrimitive.Close.Props) {
  return <DialogPrimitive.Close data-slot="dialog-close" {...props} />
}

function DialogOverlay({
  className,
  ...props
}: DialogPrimitive.Backdrop.Props) {
  return (
    <DialogPrimitive.Backdrop
      data-slot="dialog-overlay"
      className={cn(
        "fixed inset-0 isolate z-50 bg-black/10 duration-100 supports-backdrop-filter:backdrop-blur-xs data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0",
        className
      )}
      {...props}
    />
  )
}

// Safari on iPhone does not focus a button that is tapped, so the last one pressed is kept as well.
let pressed: { at: number; on: HTMLElement | null } = { at: -Infinity, on: null }
if (typeof document !== "undefined") {
  document.addEventListener("click", (e) => {
    pressed = { at: performance.now(), on: (e.target as Element).closest<HTMLElement>("a, button, [role='button']") }
  }, { capture: true })
}

/** What had focus when the dialog opened, or the button just pressed when nothing did. */
function focusedNow() {
  const on = document.activeElement
  if (on instanceof HTMLElement && on !== document.body) return on
  return performance.now() - pressed.at < 1000 ? pressed.on : null
}

/**
 * The part that is there only while the dialog is open. What opened it is read as this first renders: a
 * field with `autoFocus` takes the focus as soon as it is in the page, and by then it is too late to ask.
 */
function DialogPopup(props: DialogPrimitive.Popup.Props) {
  const [opener] = React.useState(focusedNow)
  return <DialogPrimitive.Popup finalFocus={() => (opener?.isConnected ? opener : null)} {...props} />
}

/**
 * The title and the close button stay at the top as the rest scrolls. Say so in `--dialog-gap` when the
 * parts are not 1rem apart, as the close button takes up no room of its own.
 */
function DialogContent({
  className,
  children,
  showCloseButton = true,
  ...props
}: DialogPrimitive.Popup.Props & {
  showCloseButton?: boolean
}) {
  return (
    <DialogPortal>
      <DialogOverlay />
      <DialogPopup
        data-slot="dialog-content"
        className={cn(
          "fixed top-1/2 left-1/2 z-50 flex max-h-[calc(100dvh-2rem)] w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 overflow-y-auto overscroll-contain rounded-xl bg-popover p-4 text-sm text-popover-foreground ring-1 ring-foreground/10 duration-100 outline-none *:shrink-0 [&>form.contents>*]:shrink-0 sm:max-w-sm data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95",
          className
        )}
        {...props}
      >
        {children}
        {/* Last to reach with Tab, first to the eye. */}
        {showCloseButton && (
          <div className="sticky top-0 z-20 order-first -mb-[var(--dialog-gap,1rem)] h-0">
            <DialogPrimitive.Close
              data-slot="dialog-close"
              render={
                <Button
                  variant="ghost"
                  className="absolute -top-2 -right-2"
                  size="icon-sm"
                />
              }
            >
              <XIcon
              />
              <span className="sr-only">Close</span>
            </DialogPrimitive.Close>
          </div>
        )}
      </DialogPopup>
    </DialogPortal>
  )
}

/** No box of its own, so the title can stay while the description scrolls away under it. */
function DialogHeader({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="dialog-header"
      className={cn("contents *:shrink-0", className)}
      {...props}
    />
  )
}

function DialogFooter({
  className,
  showCloseButton = false,
  children,
  ...props
}: React.ComponentProps<"div"> & {
  showCloseButton?: boolean
}) {
  return (
    <div
      data-slot="dialog-footer"
      className={cn(
        "-mx-4 -mb-4 flex flex-col-reverse gap-2 rounded-b-xl border-t bg-muted/50 p-4 sm:flex-row sm:justify-end",
        className
      )}
      {...props}
    >
      {children}
      {showCloseButton && (
        <DialogPrimitive.Close render={<Button variant="outline" />}>
          Close
        </DialogPrimitive.Close>
      )}
    </div>
  )
}

function DialogTitle({ className, ...props }: DialogPrimitive.Title.Props) {
  return (
    <DialogPrimitive.Title
      data-slot="dialog-title"
      className={cn(
        "font-heading text-base leading-none font-medium",
        className,
        // Sticky counts from inside the dialog's padding, so the part above is drawn by `before`.
        "sticky -top-3 z-10 -mx-4 -mt-3 -mb-2 bg-popover pt-3 pr-12 pb-2 pl-4 before:absolute before:inset-x-0 before:bottom-full before:h-3 before:bg-popover"
      )}
      {...props}
    />
  )
}

function DialogDescription({
  className,
  ...props
}: DialogPrimitive.Description.Props) {
  return (
    <DialogPrimitive.Description
      data-slot="dialog-description"
      className={cn(
        "mt-[calc(0.5rem-var(--dialog-gap,1rem))] text-sm text-muted-foreground *:[a]:underline *:[a]:underline-offset-3 *:[a]:hover:text-foreground",
        className
      )}
      {...props}
    />
  )
}

export {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogOverlay,
  DialogPortal,
  DialogTitle,
  DialogTrigger,
}
