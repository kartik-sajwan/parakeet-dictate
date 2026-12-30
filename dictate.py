"""Push-to-talk dictation with parakeet-server (parakeet.cpp).

Hold the dictate key (F9; right Option on macOS), speak, release: the text is pasted into the
active window. F8 cycles the mode (auto / code / prose), F10 quits.
"""
import ctypes
import io
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
import wave

import numpy as np
import pyperclip
import sounddevice as sd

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
MODEL = path_env("PARAKEET_MODEL", r"C:\path\to\eou-120m.gguf" if IS_WIN else "~/models/nemotron-3.5-asr-streaming-0.6b-q8_0.gguf")
SERVER = path_env("PARAKEET_SERVER", r"C:\path\to\parakeet.cpp\build\examples\server\Release\parakeet-server.exe"
                  if IS_WIN else "~/github_repos/parakeet.cpp/build/examples/server/parakeet-server")
PORT = 8080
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
MODES = ("auto", "code", "prose")
mode = MODES.index(os.environ.get("PARAKEET_MODE", "auto"))
frames, recording = [], False
lock = threading.Lock()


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


def start_server():
    """Reuse a running parakeet-server, or launch one. Returns the process we started (or None)."""
    if server_up():
        return None
    if not os.path.isfile(SERVER):
        raise SystemExit("parakeet-server is not running and SERVER does not point to parakeet-server.exe")
    log = open("parakeet-server.log", "wb")
    p = subprocess.Popen([SERVER, "--model", MODEL, "--host", "127.0.0.1", "--port", str(PORT)],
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


def paste(text):
    try:
        old = pyperclip.paste()
    except Exception:
        old = None
    pyperclip.copy(text)
    send_paste()
    time.sleep(0.3)
    if old is not None:
        pyperclip.copy(old)


def process(pcm, code):
    if len(pcm) < SR * 2 * 0.3:  # under 0.3 s: accidental tap
        return
    with lock:
        try:
            raw = transcribe(pcm)
        except Exception as e:
            print("ASR error:", e)
            return
    text = textfix.clean(raw, code)
    print("%s | %s -> %s" % ("code" if code else "prose", ascii(raw), ascii(text)))
    if text:
        paste(text if code else text + " ")


def on_audio(indata, n, t, status):
    if recording:
        frames.append(indata.copy())


def on_press(name):
    global recording, mode
    if name == EXIT_KEY:
        return True  # stop listening
    if name == MODE_KEY:
        mode = (mode + 1) % len(MODES)
        print("mode:", MODES[mode])
    elif name == HOTKEY and not recording:
        frames.clear()
        recording = True


def on_release(name):
    global recording
    if name == HOTKEY and recording:
        recording = False
        pcm = np.concatenate(frames).tobytes() if frames else b""
        threading.Thread(target=process, args=(pcm, is_code()), daemon=True).start()


if __name__ == "__main__":
    if IS_MAC and not {HOTKEY, MODE_KEY, EXIT_KEY} <= macos.KEY_NAMES:
        raise SystemExit("Unknown key name. Use one of: " + ", ".join(sorted(macos.KEY_NAMES)))
    server = start_server()
    try:
        with sd.InputStream(samplerate=SR, channels=1, dtype="int16", callback=on_audio):
            print("Ready. Hold %s to dictate | %s mode (auto/code/prose) | %s quit" % (HOTKEY, MODE_KEY, EXIT_KEY))
            listen(on_press, on_release)
    finally:
        if server:
            server.terminate()