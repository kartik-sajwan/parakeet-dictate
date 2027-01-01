"""widget.py - a small floating pill that shows the live transcription (macOS only, AppKit).

The panel never takes focus or mouse clicks, so the paste still goes to the app you were typing in.
Create it on the main thread and call run() there (it pumps the AppKit run loop, so Ctrl+C keeps
working); every other method is safe to call from any thread.

Self-test: `python widget.py` shows the pill with some fake live text.
"""
import queue

from AppKit import (NSApplication, NSApplicationActivationPolicyAccessory, NSBackingStoreBuffered, NSColor,
                    NSFont, NSLineBreakByTruncatingHead, NSPanel, NSScreen, NSStatusWindowLevel, NSTextField,
                    NSView, NSWindowCollectionBehaviorCanJoinAllSpaces,
                    NSWindowCollectionBehaviorFullScreenAuxiliary, NSWindowCollectionBehaviorStationary,
                    NSWindowStyleMaskBorderless, NSWindowStyleMaskNonactivatingPanel)
from Foundation import NSDate, NSMakeRect, NSRunLoop

WIDTH, HEIGHT = 460, 46


class Widget:
    def __init__(self):
        app = NSApplication.sharedApplication()
        app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon, never takes focus
        app.finishLaunching()
        self.q, self.last, self.cur = queue.Queue(), 0, 0
        self.placeholder, self.working = True, False
        self.panel = panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, WIDTH, HEIGHT),
            NSWindowStyleMaskBorderless | NSWindowStyleMaskNonactivatingPanel, NSBackingStoreBuffered, False)
        panel.setLevel_(NSStatusWindowLevel)
        panel.setOpaque_(False)
        panel.setBackgroundColor_(NSColor.clearColor())
        panel.setHasShadow_(True)
        panel.setIgnoresMouseEvents_(True)
        panel.setHidesOnDeactivate_(False)
        panel.setCollectionBehavior_(NSWindowCollectionBehaviorCanJoinAllSpaces
                                     | NSWindowCollectionBehaviorStationary
                                     | NSWindowCollectionBehaviorFullScreenAuxiliary)
        view = NSView.alloc().initWithFrame_(NSMakeRect(0, 0, WIDTH, HEIGHT))
        view.setWantsLayer_(True)
        view.layer().setCornerRadius_(HEIGHT / 2)
        view.layer().setBackgroundColor_(NSColor.colorWithCalibratedWhite_alpha_(0.1, 0.94).CGColor())
        self.dot = NSView.alloc().initWithFrame_(NSMakeRect(18, (HEIGHT - 10) / 2, 10, 10))
        self.dot.setWantsLayer_(True)
        self.dot.layer().setCornerRadius_(5)
        self.label = label = NSTextField.alloc().initWithFrame_(
            NSMakeRect(38, (HEIGHT - 22) / 2, WIDTH - 58, 22))
        label.setEditable_(False)
        label.setSelectable_(False)
        label.setBordered_(False)
        label.setDrawsBackground_(False)
        label.setFont_(NSFont.systemFontOfSize_(15))
        label.cell().setWraps_(False)
        label.cell().setUsesSingleLineMode_(True)
        label.cell().setLineBreakMode_(NSLineBreakByTruncatingHead)  # a long text shows its end
        view.addSubview_(self.dot)
        view.addSubview_(label)
        panel.setContentView_(view)

    # ---- thread-safe API. The id from listening() keeps a late call from an old utterance
    # ---- from touching a newer one.
    def listening(self):
        self.last += 1
        i = self.last
        self.q.put(lambda: self._show(i))
        return i

    def text(self, i, s):
        self.q.put(lambda: self._text(i, s))

    def busy(self, i):
        self.q.put(lambda: self._busy(i))

    def hide(self, i):
        self.q.put(lambda: self._hide(i))

    def run(self, stop):
        """Pump the AppKit run loop on the main thread until the threading.Event `stop` is set."""
        loop = NSRunLoop.currentRunLoop()
        while not stop.is_set():
            try:
                task = self.q.get(timeout=0.03)
            except queue.Empty:
                task = None
            while task:
                try:
                    task()
                except Exception as e:
                    print("widget error:", e)
                try:
                    task = self.q.get_nowait()
                except queue.Empty:
                    task = None
            loop.runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.01))
        self.panel.orderOut_(None)

    # ---- main thread only
    def _paint(self, s, dim=False):
        self.placeholder = dim
        self.label.setStringValue_(s)
        self.label.setTextColor_(NSColor.colorWithCalibratedWhite_alpha_(1.0, 0.55 if dim else 1.0))
        self._recolor()

    def _recolor(self):  # red while listening, orange once the key is up
        color = NSColor.systemOrangeColor() if self.working else NSColor.systemRedColor()
        self.dot.layer().setBackgroundColor_(color.CGColor())

    def _placeholder(self):
        self._paint("Transcribing\u2026" if self.working else "Listening\u2026", dim=True)

    def _show(self, i):
        self.cur, self.working = i, False
        self._placeholder()
        frame = NSScreen.mainScreen().visibleFrame()
        self.panel.setFrameOrigin_((frame.origin.x + (frame.size.width - WIDTH) / 2, frame.origin.y + 90))
        self.panel.orderFrontRegardless()

    def _text(self, i, s):
        if i == self.cur:
            self._paint(s) if s else self._placeholder()

    def _busy(self, i):
        if i == self.cur:
            self.working = True
            self._placeholder() if self.placeholder else self._recolor()

    def _hide(self, i):
        if i == self.cur:
            self.panel.orderOut_(None)


if __name__ == "__main__":
    import threading
    import time

    widget, done = Widget(), threading.Event()

    def demo():
        i = widget.listening()
        time.sleep(1.2)
        words = "hello this is a live transcription demo and the pill keeps showing the newest words".split()
        for n in range(1, len(words) + 1):
            widget.text(i, " ".join(words[:n]))
            time.sleep(0.25)
        widget.busy(i)
        time.sleep(1.0)
        widget.hide(i)
        time.sleep(0.5)
        done.set()

    threading.Thread(target=demo, daemon=True).start()
    widget.run(done)