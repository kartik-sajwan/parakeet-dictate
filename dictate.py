"""Push-to-talk dictation with parakeet.cpp.

Hold the dictate key (F9; right Option on macOS), speak, release: the text is pasted into the
active window. F8 cycles the mode (auto / code / prose), F10 quits.

    python dictate.py --list              # the models in PARAKEET_MODELS_DIR
    python dictate.py --model nemotron    # a file name or part of one (asks if you leave it out)
"""
import argparse
import ctypes
import io
import json
import os
import queue
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import wave

import pyperclip
import sounddevice as sd

import capi
import textfix

IS_MAC = sys.platform == "darwin"
IS_WIN = sys.platform == "win32"
if IS_MAC:
    import macos  # Quartz hotkeys and Cmd+V: pynput's listener aborts the process on macOS 26+
else:
    from pynput import keyboard


def path_env(name, default):
    return os.path.expanduser(os.environ.get(name, default))


# ---- edit these (or set the PARAKEET_* environment variables) ----
MODELS_DIR = path_env("PARAKEET_MODELS_DIR", "~/models")  # the .gguf files to choose from
# "capi": libparakeet in-process, decodes while you speak (macOS default). "server": parakeet-server over HTTP.
BACKEND = os.environ.get("PARAKEET_BACKEND", "capi" if IS_MAC else "server")
LIB = path_env("PARAKEET_LIB", r"C:\path\to\parakeet.cpp\build-shared\Release\parakeet.dll" if IS_WIN else
               "~/github_repos/parakeet.cpp/build-shared/libparakeet." + ("dylib" if IS_MAC else "so"))
SERVER = path_env("PARAKEET_SERVER", r"C:\path\to\parakeet.cpp\build\examples\server\Release\parakeet-server.exe"
                  if IS_WIN else "~/github_repos/parakeet.cpp/build/examples/server/parakeet-server")
PORT = 8080
LANG = os.environ.get("PARAKEET_LANG", "")  # Nemotron models: en, de, es, ja-JP, auto ("" = the model's default)
WIDGET = os.environ.get("PARAKEET_WIDGET", "1" if IS_MAC else "0") == "1"  # floating live-transcription pill (macOS)
# key names: f1-f20, alt_r, cmd_r, ... (MacBook F-keys need Fn unless "Use F1, F2, etc. as standard function keys" is on)
HOTKEY = os.environ.get("PARAKEET_HOTKEY", "alt_r" if IS_MAC else "f9")  # hold to dictate
MODE_KEY = os.environ.get("PARAKEET_MODE_KEY", "f8")                      # cycle auto / code / prose
EXIT_KEY = os.environ.get("PARAKEET_EXIT_KEY", "f10")
# "auto" mode switches to code mode when the window title (Windows) or app name (macOS) contains one of these
CODE_APPS = (("code", "cursor", "terminal", "iterm", "pycharm", "intellij", "webstorm", "android studio",
              "sublime", "warp", "ghostty", "wezterm", "alacritty", "kitty", "windsurf") if IS_MAC else
             ("visual studio code", "cursor", "pycharm", "intellij", "android studio", "powershell",
              "windows terminal", "command prompt", "cmd.exe", "git bash", "vim", "sublime",
              "notepad++", "jupyter"))
# -------------------------------------------------------------------------------------

SR = 16000
MIN_BYTES = int(SR * 2 * 0.3)  # shorter than 0.3 s of 16-bit audio: an accidental tap
TAIL_SILENCE = 0.6             # streaming: silence fed after you stop, so the model can fire <EOU>
MODES = ("auto", "code", "prose")
mode = MODES.index(os.environ.get("PARAKEET_MODE", "auto"))
recording, session, asr, widget = False, None, None, None
paste_lock = threading.Lock()


NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never route localhost via a proxy


def make_wav(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm)
    return buf.getvalue()


def server_up():
    try:
        with HTTP.open("http://127.0.0.1:%d/health" % PORT, timeout=1) as r:
            return r.status == 200
    except Exception:
        return False


def start_server(model):
    """Reuse a running parakeet-server, or launch one. Returns the process we started (or None)."""
    if server_up():
        print("parakeet-server is already running on port %d: using it (it keeps the model it started with)" % PORT)
        return None
    if not os.path.isfile(SERVER):
        raise SystemExit("parakeet-server is not running and SERVER does not point to the parakeet-server binary")
    log = open("parakeet-server.log", "wb")
    p = subprocess.Popen([SERVER, "--model", model, "--host", "127.0.0.1", "--port", str(PORT)],
                         stdout=log, stderr=log, creationflags=NO_WINDOW)
    for _ in range(200):
        if server_up():
            return p
        if p.poll() is not None:
            break
        time.sleep(0.3)
    p.terminate()
    raise SystemExit("parakeet-server did not start, see parakeet-server.log")


def transcribe(pcm):
    """16 kHz mono int16 bytes -> raw text, via parakeet-server (the model stays loaded)."""
    b = uuid.uuid4().hex
    body = (("--%s\r\nContent-Disposition: form-data; name=\"response_format\"\r\n\r\njson\r\n"
             "--%s\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n"
             "Content-Type: audio/wav\r\n\r\n" % (b, b)).encode()
            + make_wav(pcm) + ("\r\n--%s--\r\n" % b).encode())
    req = urllib.request.Request(
        "http://127.0.0.1:%d/v1/audio/transcriptions" % PORT, data=body,
        headers={"Content-Type": "multipart/form-data; boundary=" + b})
    with HTTP.open(req, timeout=60) as r:
        text = json.loads(r.read().decode("utf-8"))["text"].strip()
    return text + " <EOU>" if text else ""  # releasing the key ends the utterance -> full stop


def list_models():
    try:
        return sorted(n for n in os.listdir(MODELS_DIR) if n.lower().endswith(".gguf"))
    except OSError:
        return []


def pick_model(want):
    """Resolve --model / PARAKEET_MODEL (a path, a file name or part of one); without it, ask."""
    names = list_models()
    if want:
        want = os.path.expanduser(want)
        if os.path.isfile(want):
            return want
        low = want.lower()
        hits = [n for n in names if low in (n.lower(), n[:-5].lower())] or [n for n in names if low in n.lower()]
        if len(hits) == 1:
            return os.path.join(MODELS_DIR, hits[0])
        if hits:
            raise SystemExit("'%s' matches several models: %s" % (want, ", ".join(hits)))
        if BACKEND == "server":
            return want  # parakeet-server also resolves aliases (eou-120m) and URLs itself
        raise SystemExit("No model matches '%s' in %s (see --list)" % (want, MODELS_DIR))
    if not names:
        raise SystemExit("No .gguf files in %s: put models there or set PARAKEET_MODELS_DIR" % MODELS_DIR)
    if len(names) == 1:
        return os.path.join(MODELS_DIR, names[0])
    if not sys.stdin.isatty():
        raise SystemExit("Several models in %s: pass --model (see --list)" % MODELS_DIR)
    print("Models in %s:" % MODELS_DIR)
    for i, n in enumerate(names, 1):
        print("  %d) %s  (%d MB)" % (i, n, os.path.getsize(os.path.join(MODELS_DIR, n)) // 2 ** 20))
    while True:
        answer = input("Select a model [1-%d]: " % len(names)).strip()
        if answer.isdigit() and 1 <= int(answer) <= len(names):
            return os.path.join(MODELS_DIR, names[int(answer) - 1])


class ServerSession:
    """One utterance for parakeet-server: the audio is sent when you release the key."""
    def __init__(self):
        self.buf = []

    def feed(self, pcm):
        self.buf.append(pcm)

    def finish(self):
        pcm = b"".join(self.buf)
        return transcribe(pcm) if len(pcm) >= MIN_BYTES else ""


class ServerASR:
    """parakeet-server over HTTP (the model stays loaded in the server process)."""
    def __init__(self, model):
        self.proc = start_server(model)
        self.info = "parakeet-server"

    def start(self, on_text=None):
        return ServerSession()

    def close(self):
        if self.proc:
            self.proc.terminate()


class OfflineSession(ServerSession):
    """libparakeet with an offline-only model (tdt_ctc): decoded when you release the key."""
    def __init__(self, owner):
        super().__init__()
        self.owner = owner

    def finish(self):
        pcm = b"".join(self.buf)
        if len(pcm) < MIN_BYTES:
            return ""
        with self.owner.lock:
            return self.owner.model.transcribe(capi.to_floats(pcm), LANG)


class StreamSession:
    """libparakeet with a streaming model: a worker thread decodes the mic audio while you speak."""
    def __init__(self, owner, on_text=None):
        self.owner, self.on_text, self.q, self.n, self.parts, self.error = owner, on_text, queue.Queue(), 0, [], None
        self.worker = threading.Thread(target=self._run, daemon=True)
        self.worker.start()

    def feed(self, pcm):
        self.n += len(pcm)
        self.q.put(pcm)

    def _feed(self, stream, floats):
        text, eou = self.owner.model.feed(stream, floats)
        self.parts.append(text)
        if eou:
            self.parts.append(" <EOU> ")
        if self.on_text and (text or eou):
            self.on_text("".join(self.parts))  # live text, e.g. for the widget

    def _run(self):
        model = self.owner.model
        with self.owner.lock:  # one stream at a time on a model
            try:
                stream = model.stream_begin(LANG)
            except Exception as e:
                self.error = e
                return
            try:
                while True:
                    pcm = self.q.get()
                    if pcm is None:
                        break
                    self._feed(stream, capi.to_floats(pcm))
                if self.n >= MIN_BYTES:
                    self._feed(stream, capi.silence(TAIL_SILENCE))
                    self.parts.append(model.finalize(stream))
            except Exception as e:
                self.error = e
            finally:
                model.stream_free(stream)

    def finish(self):
        self.q.put(None)
        self.worker.join()
        if self.error:
            raise self.error
        return "".join(self.parts) if self.n >= MIN_BYTES else ""


class CApiASR:
    """libparakeet in-process (build it with -DPARAKEET_SHARED=ON): the model stays loaded here."""
    def __init__(self, model):
        if not os.path.isfile(LIB):
            raise SystemExit("libparakeet not found at %s.\nBuild it once:\n"
                             "  cd ~/parakeet.cpp && cmake -B build-shared -DPARAKEET_SHARED=ON "
                             "&& cmake --build build-shared -j\nthen set PARAKEET_LIB, "
                             "or run with --backend server." % LIB)
        print("Loading %s ..." % os.path.basename(model))
        try:
            self.model = capi.Parakeet(LIB, model)
        except (OSError, RuntimeError) as e:
            raise SystemExit(str(e))
        self.lock = threading.Lock()
        self.info = ("streaming" if self.model.can_stream else "offline, decoded when you release the key") + \
                    (", <EOU> events" if self.model.has_eou else "")

    def start(self, on_text=None):
        return StreamSession(self, on_text) if self.model.can_stream else OfflineSession(self)

    def close(self):
        with self.lock:  # wait for a decode that is still running
            self.model.close()


def make_asr(model):
    return ServerASR(model) if BACKEND == "server" else CApiASR(model)


if IS_MAC:
    listen, send_paste, active_app = macos.listen, macos.paste, macos.frontmost_app
else:
    kb = keyboard.Controller()

    def _name(key):
        return getattr(key, "name", None) or getattr(key, "char", None)

    def listen(on_down, on_up):
        """Block, calling on_down(name) / on_up(name); stop when on_down returns True."""
        def down(key):
            if on_down(_name(key)):
                return False

        with keyboard.Listener(on_press=down, on_release=lambda key: on_up(_name(key))) as listener:
            listener.join()

    def send_paste():
        with kb.pressed(keyboard.Key.ctrl):
            kb.press("v")
            kb.release("v")

    def active_app():
        """Lower-case title of the active window (Windows only)."""
        try:
            u = ctypes.windll.user32
            h = u.GetForegroundWindow()
            n = u.GetWindowTextLengthW(h)
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            return b.value.lower()
        except Exception:
            return ""


def is_code():
    m = MODES[mode]
    return m == "code" or (m == "auto" and any(a in active_app() for a in CODE_APPS))


def paste(text, done=None):
    with paste_lock:  # overlapping utterances must not interleave their clipboard save/restore
        try:
            old = pyperclip.paste()
        except Exception:
            old = None
        pyperclip.copy(text)
        send_paste()
        if done:
            done()  # e.g. hide the widget the moment the text lands
        time.sleep(0.3)
        if old is not None:
            pyperclip.copy(old)


def hide_widget(wid):
    if widget:
        widget.hide(wid)


def start_session():
    """Called when the dictate key goes down. The mode is fixed now, so the live text matches the paste."""
    code = is_code()
    wid = widget.listening() if widget else 0
    on_text = (lambda raw: widget.text(wid, textfix.clean(raw, code))) if widget else None
    s = asr.start(on_text)
    s.code, s.wid = code, wid
    return s


def process(utterance):
    code, wid = utterance.code, utterance.wid
    try:
        raw = utterance.finish()
    except Exception as e:
        print("ASR error:", e)
        hide_widget(wid)
        return
    text = textfix.clean(raw, code)
    print("%s | %s -> %s" % ("code" if code else "prose", ascii(raw), ascii(text)))
    if text:
        paste(text if code else text + " ", done=lambda: hide_widget(wid))
    else:
        hide_widget(wid)


def on_audio(indata, n, t, status):
    if recording:
        session.feed(indata.tobytes())


def on_press(name):
    global recording, mode, session
    if name == EXIT_KEY:
        return True  # stop listening
    if name == MODE_KEY:
        mode = (mode + 1) % len(MODES)
        print("mode:", MODES[mode])
    elif name == HOTKEY and not recording:
        session = start_session()
        recording = True


def on_release(name):
    global recording
    if name == HOTKEY and recording:
        recording = False
        if widget:
            widget.busy(session.wid)
        threading.Thread(target=process, args=(session,), daemon=True).start()


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Push-to-talk dictation with parakeet.cpp")
    p.add_argument("--model", help="path, file name or part of a file name in PARAKEET_MODELS_DIR "
                                   "(default: $PARAKEET_MODEL, else ask)")
    p.add_argument("--list", action="store_true", help="list the models in PARAKEET_MODELS_DIR and exit")
    p.add_argument("--backend", choices=("capi", "server"), help="libparakeet in-process, or parakeet-server")
    p.add_argument("--lang", help="Nemotron language: en, de, es, ja-JP or auto")
    p.add_argument("--no-widget", action="store_true", help="don't show the floating live-transcription pill")
    return p.parse_args(argv)


def make_widget():
    if not IS_MAC:
        print("The widget is macOS only: continuing without it")
        return None
    try:
        import widget as widget_module  # AppKit: needs pyobjc-framework-Quartz (it brings Cocoa)
        return widget_module.Widget()
    except Exception as e:  # dictation must work even if the pill can't be built
        print("Widget disabled: %s" % e)
        return None


def main():
    global BACKEND, LANG, asr, widget
    args = parse_args()
    BACKEND = args.backend or BACKEND
    LANG = LANG if args.lang is None else args.lang
    if args.list:
        print("\n".join(list_models()) or "No .gguf files in " + MODELS_DIR)
        return
    if IS_MAC and not {HOTKEY, MODE_KEY, EXIT_KEY} <= macos.KEY_NAMES:
        raise SystemExit("Unknown key name. Use one of: " + ", ".join(sorted(macos.KEY_NAMES)))
    model = pick_model(args.model or os.environ.get("PARAKEET_MODEL"))
    asr = make_asr(model)
    try:
        widget = make_widget() if WIDGET and not args.no_widget else None
        with sd.InputStream(samplerate=SR, channels=1, dtype="int16", callback=on_audio):
            print("Ready: %s (%s, %s). Hold %s to dictate | %s mode (auto/code/prose) | %s quit"
                  % (os.path.basename(model), BACKEND, asr.info, HOTKEY, MODE_KEY, EXIT_KEY))
            if widget is None:
                listen(on_press, on_release)
            else:  # AppKit must own the main thread, so the keys are read on another one
                done, errors = threading.Event(), []

                def keys():
                    try:
                        listen(on_press, on_release)
                    except BaseException as e:
                        errors.append(e)
                    finally:
                        done.set()

                threading.Thread(target=keys, daemon=True).start()
                widget.run(done)
                if errors:
                    raise errors[0]
    finally:
        asr.close()


if __name__ == "__main__":
    main()