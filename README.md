# Parakeet Dictate

> [!WARNING]
> **This is a vibe-coded project.** It was written with an AI assistant and has only been tested against stubs and a fake server, not end to end on real Windows or macOS machines, and it has had no security review. Take the necessary caution and read the code before you run it. It records your microphone, listens to global key presses, overwrites your clipboard while pasting, simulates keystrokes into the active window and launches a local server process. Use it at your own risk.

Push-to-talk dictation for Windows and macOS. Hold a key, speak, release: the text is pasted into whatever window has focus.

Speech recognition runs locally with [parakeet.cpp](https://github.com/mudler/parakeet.cpp) and NVIDIA's `parakeet_realtime_eou_120m-v1` model. Audio never leaves your machine (the server listens on `127.0.0.1`).

```
mic -> WAV -> parakeet-server -> textfix.py -> clipboard paste (Ctrl+V)
```

## Requirements

- Windows or macOS, and conda (or any Python 3.10+)
- parakeet.cpp built from source, which gives you `parakeet-server` (`parakeet-server.exe` on Windows)
- The `parakeet_realtime_eou_120m-v1` model as a GGUF file (see [mudler/parakeet-cpp-gguf](https://huggingface.co/mudler/parakeet-cpp-gguf)), or the server alias `eou-120m`

## Install

Create an environment (Windows and macOS):

```sh
conda create -n parakeet311 python=3.11 -y
conda activate parakeet311
python -m pip install -U pip
```

Then install the dependencies for your platform:

```sh
# macOS (no pynput, see the macOS section)
pip install sounddevice pyperclip numpy pyobjc-framework-Quartz
```

```powershell
# Windows
pip install sounddevice pynput pyperclip numpy
```

Optional on both, to turn number words into digits ("twenty five" -> 25):

```sh
pip install text2num
```

Run `conda activate parakeet311` in every new terminal before starting the script.

## Run

Set the two paths (or edit them at the top of `dictate.py`), then start it:

```powershell
# Windows
$env:PARAKEET_MODEL  = "C:\models\eou-120m.gguf"
$env:PARAKEET_SERVER = "C:\parakeet.cpp\build\examples\server\Release\parakeet-server.exe"
python dictate.py
```

```sh
# macOS
export PARAKEET_MODEL=~/models/eou-120m.gguf
export PARAKEET_SERVER=~/parakeet.cpp/build/examples/server/parakeet-server
python dictate.py
```

The script starts `parakeet-server` if it is not already running and stops it on exit. Server output goes to `parakeet-server.log`.

| Key | Action |
| --- | --- |
| Hold **F9** (macOS: right **Option**) | Record; release to transcribe and paste |
| **F8** | Cycle mode: `auto` -> `code` -> `prose` |
| **F10** | Quit (or Ctrl+C) |

On a MacBook the F-keys are media keys unless you hold Fn or turn on "Use F1, F2, etc. keys as standard function keys". Change any key with `PARAKEET_HOTKEY`, `PARAKEET_MODE_KEY` and `PARAKEET_EXIT_KEY` (names such as `f13`, `alt_r`, `cmd_r`).

## Modes

- **prose**: capitalises sentences, fixes "i" and tech names (GitHub, API, ...), and only converts safe spoken symbols.
- **code**: no capitalisation, and words like "equals", "plus", "dash" and "dot" become symbols.
- **auto** (default): code mode when the active window title (Windows) or frontmost app name (macOS) matches `CODE_APPS` (VS Code, terminals, PyCharm, ...), prose otherwise. Start in a fixed mode with `PARAKEET_MODE=prose` or `code`.

## What you can say

| You say | You get |
| --- | --- |
| hello comma how are you question mark | Hello, how are you? |
| send it to john at gmail dot com | Send it to john@gmail.com |
| h t t p s colon slash slash github dot com slash openai | https://github.com/openai |
| thanks folded hands emoji | Thanks 🙏 |
| name equals double quote bob double quote *(code)* | `name = "bob"` |
| user dot name equals snake case max retries *(code)* | `user.name = max_retries` |
| camel case get user name open paren close paren *(code)* | `getUserName()` |
| scratch that | drops everything said so far in this recording |

- **Punctuation**: comma, period / full stop, question mark, exclamation mark, semicolon, colon, new line, new paragraph, open/close paren, bracket, brace and quote, double quote (opens, then closes).
- **Symbols**: at sign, slash, backslash, underscore, hyphen, hashtag, dollar / euro / rupee sign, percent sign, ampersand, tilde, asterisk.
- **Code mode only**: equals, double equals, not equals, less than, greater than (or equal to), plus, minus, times, divided by, arrow, fat arrow, double ampersand, pipe, dash, double dash, dot, dot slash, space, no space, tab.
- **Case commands**: camel case, pascal case, snake case, kebab case, constant case, title case, all caps. They apply to the words that follow, up to the next symbol or "end case". `dunder init` gives `__init__`, and `cap john` gives `John`.
- **Other**: `spell j o h n` gives `john`, "um" / "uh" are dropped, and "twenty five dollars", "fifty percent" and "ten colon thirty p m" become `$25`, `50%` and `10:30 PM` (number words need `text2num`).
- **URLs and emails**: "dot", "slash", "dash" and "underscore" become symbols inside a URL. Emails work for the domains in `MAIL_DOMAINS`; for others say "at sign".

Try the rules without a microphone: `python textfix.py`

## Full stops and `<EOU>`

The model marks the end of an utterance with an `<EOU>` token, but parakeet-server decodes offline and does not report it. So releasing the key is treated as the end of the utterance: the script appends `<EOU>`, which becomes a full stop in prose mode and is dropped in code mode (`EOU_IN_PROSE` / `EOU_IN_CODE` in `textfix.py`). For stops in the middle of a recording, say "full stop" or "question mark".

## Configuration

- `dictate.py`: `MODEL`, `SERVER`, `PORT` (default 8080), `CODE_APPS`, and the env vars `PARAKEET_MODEL`, `PARAKEET_SERVER`, `PARAKEET_HOTKEY`, `PARAKEET_MODE_KEY`, `PARAKEET_EXIT_KEY`, `PARAKEET_MODE`.
- `textfix.py`: `EOU_IN_PROSE`, `EOU_IN_CODE`, `MAIL_DOMAINS`, `VOCAB` (prose-only word fixes), `PERIOD_BLOCK`, and the `add(...)` / `case(...)` tables for spoken symbols and commands.

## macOS

- **Permissions**: allow the terminal app you run this from (Terminal, iTerm2, VS Code, ...) under System Settings > Privacy & Security: **Microphone**, **Input Monitoring** (hotkeys) and **Accessibility** (paste). Restart the terminal afterwards. No hotkeys means Input Monitoring is missing; text that never appears means Accessibility is missing.
- **Why not pynput**: its keyboard listener aborts the whole process on macOS 26+, so `macos.py` reads key codes from a Quartz event tap and sends Cmd+V with Quartz instead.
- **Self-test**: `python macos.py` prints the keys you press and the frontmost app name. Use it to check permissions and key names, and to see what to add to `CODE_APPS`.
- **Limits**: Cmd+V is sent as key code 9, the V key on QWERTY, AZERTY and QWERTZ layouts (not Dvorak). The Fn/Globe key can't be used as the dictate key.
- **`No module named 'CoreFoundation'` (or `Quartz`)**: pyobjc isn't installed in the environment you ran. Activate it (`conda activate parakeet311`), run `python -m pip install pyobjc-framework-Quartz`, and check with `python -c "import Quartz, CoreFoundation"`.
- **Downloaded binary** instead of a local build: remove the quarantine flag with `xattr -d com.apple.quarantine <file>`.

## Troubleshooting

- **"parakeet-server did not start"**: read `parakeet-server.log`, or run `parakeet-server.exe --model <gguf> --port 8080` by hand. If you use the `eou-120m` alias, the first run downloads the model and can exceed the script's 60 s wait; run it by hand once first.
- **Port already in use**: change `PORT`.
- **Nothing is pasted into an admin window**: run the script as administrator.
- **GPU backend problems**: parakeet.cpp documents `PARAKEET_DEVICE=cpu` to force CPU (documented for its CLI; not verified for the server).

## Files

- `dictate.py`: hotkeys, microphone, server client, paste
- `macos.py`: macOS only: hotkeys, Cmd+V and frontmost app via Quartz
- `textfix.py`: the text rules (spoken punctuation, symbols, URLs, numbers, case commands)
