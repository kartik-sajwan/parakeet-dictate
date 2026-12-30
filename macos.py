"""macOS helpers for dictate.py: global hotkeys, Cmd+V and the frontmost app, using Quartz only.

pynput is avoided on purpose: its keyboard listener aborts the whole process on macOS 26+ (it calls
the Text Services Manager from a background thread). A Quartz event tap that only reads raw key
codes never touches that API.

    pip install pyobjc-framework-Quartz

Allow the terminal app you run this from under System Settings > Privacy & Security:
Input Monitoring (hotkeys), Accessibility (paste) and Microphone. Then restart the terminal.

Self-test: `python macos.py` prints the key names you press and the frontmost app.
"""
import re
import subprocess
import threading

from CoreFoundation import (CFMachPortCreateRunLoopSource, CFRunLoopAddSource, CFRunLoopGetCurrent,
                            CFRunLoopRun, CFRunLoopStop, kCFRunLoopCommonModes)
from Quartz import (CGEventCreateKeyboardEvent, CGEventGetFlags, CGEventGetIntegerValueField, CGEventPost,
                    CGEventSetFlags, CGEventTapCreate, CGEventTapEnable, kCGEventFlagMaskCommand,
                    kCGEventFlagsChanged, kCGEventKeyDown, kCGEventKeyUp, kCGEventTapOptionListenOnly,
                    kCGHeadInsertEventTap, kCGHIDEventTap, kCGKeyboardEventAutorepeat,
                    kCGKeyboardEventKeycode, kCGSessionEventTap)

# virtual key codes (Carbon Events.h) -> name
FKEYS = {122: "f1", 120: "f2", 99: "f3", 118: "f4", 96: "f5", 97: "f6", 98: "f7", 100: "f8",
         101: "f9", 109: "f10", 103: "f11", 111: "f12", 105: "f13", 107: "f14", 113: "f15",
         106: "f16", 64: "f17", 79: "f18", 80: "f19", 90: "f20"}
# modifier key code -> (name, device-specific flag bit that is set while that key is down)
MODS = {58: ("alt_l", 0x20), 61: ("alt_r", 0x40), 55: ("cmd_l", 0x08), 54: ("cmd_r", 0x10),
        59: ("ctrl_l", 0x01), 62: ("ctrl_r", 0x2000), 56: ("shift_l", 0x02), 60: ("shift_r", 0x04)}
KEY_NAMES = set(FKEYS.values()) | {name for name, _ in MODS.values()}
TAP_DISABLED = (0xFFFFFFFE, 0xFFFFFFFF)  # event types macOS sends when it switches the tap off


def listen(on_down, on_up):
    """Block, calling on_down(name) / on_up(name); stop when on_down returns True."""
    def callback(proxy, etype, event, refcon):
        try:
            if etype in TAP_DISABLED:
                CGEventTapEnable(tap, True)
                return event
            code = CGEventGetIntegerValueField(event, kCGKeyboardEventKeycode)
            if etype == kCGEventFlagsChanged and code in MODS:
                name, bit = MODS[code]
                down = bool(CGEventGetFlags(event) & bit)
            elif etype in (kCGEventKeyDown, kCGEventKeyUp) and code in FKEYS:
                if etype == kCGEventKeyDown and CGEventGetIntegerValueField(event, kCGKeyboardEventAutorepeat):
                    return event
                name, down = FKEYS[code], etype == kCGEventKeyDown
            else:
                return event
            if not down:
                on_up(name)
            elif on_down(name):
                CFRunLoopStop(CFRunLoopGetCurrent())
        except Exception as e:
            print("key handler error:", e)
        return event

    mask = (1 << kCGEventKeyDown) | (1 << kCGEventKeyUp) | (1 << kCGEventFlagsChanged)
    tap = CGEventTapCreate(kCGSessionEventTap, kCGHeadInsertEventTap, kCGEventTapOptionListenOnly,
                           mask, callback, None)
    if tap is None:
        raise SystemExit("Cannot read the keyboard: allow your terminal app under System Settings > "
                         "Privacy & Security > Input Monitoring, then restart the terminal.")

    def run():
        CFRunLoopAddSource(CFRunLoopGetCurrent(), CFMachPortCreateRunLoopSource(None, tap, 0),
                           kCFRunLoopCommonModes)
        CGEventTapEnable(tap, True)
        CFRunLoopRun()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join()  # Ctrl+C still works while waiting


def paste():
    """Send Cmd+V. Key code 9 is the V key on QWERTY, AZERTY and QWERTZ layouts (not Dvorak)."""
    for down in (True, False):
        event = CGEventCreateKeyboardEvent(None, 9, down)
        CGEventSetFlags(event, kCGEventFlagMaskCommand)
        CGEventPost(kCGHIDEventTap, event)


def _run(*cmd):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=1).stdout.strip()


def frontmost_app():
    """Lower-case name of the frontmost app, via lsappinfo (no extra permission needed)."""
    try:
        asn = _run("lsappinfo", "front")
        # some macOS versions print ASN:0x0-1234: but only accept ASN:0x0-0x1234:
        for candidate in dict.fromkeys((asn, re.sub(r"-(?!0x)", "-0x", asn, count=1))):
            m = re.search(r'=\s*"?([^"\n]+)"?\s*$', _run("lsappinfo", "info", "-only", "name", candidate))
            if m:
                return m.group(1).lower()
    except Exception:
        pass
    return ""


if __name__ == "__main__":
    print("Frontmost app:", repr(frontmost_app()))
    print("Press F-keys or Option/Cmd/Ctrl/Shift keys (Ctrl+C quits):")
    listen(lambda name: print("down", name), lambda name: print("up  ", name))