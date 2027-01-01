# Parakeet Dictate

> [!WARNING]
> **This is a vibe-coded project.** It was written with an AI assistant and has only been tested against stubs and a fake server, not end to end on real Windows or macOS machines, and it has had no security review. Take the necessary caution and read the code before you run it. It records your microphone, listens to global key presses, overwrites your clipboard while pasting, simulates keystrokes into the active window and launches a local server process. Use it at your own risk.

Push-to-talk dictation for Windows and macOS. Hold a key, speak, release: the text is pasted into whatever window has focus.

Speech recognition runs locally with [parakeet.cpp](https://github.com/mudler/parakeet.cpp), using NVIDIA's `parakeet_realtime_eou_120m-v1`, Nemotron 3.5 streaming or `parakeet-tdt_ctc-110m` models (you pick which). Audio never leaves your machine.

```
mic -> parakeet.cpp (libparakeet in-process, or parakeet-server over HTTP) -> textfix.py -> clipboard paste
                                  \-> live text in a small floating widget while you speak (macOS)
```

## Requirements

- Windows or macOS, and conda (or any Python 3.10+)
- parakeet.cpp built from source. macOS uses `libparakeet` (a shared build, see "Models and backends"); Windows uses `parakeet-server.exe`
- One or more GGUF models in a folder (default `~/models`), for example `parakeet_realtime_eou_120m-v1`, `nemotron-3.5-asr-streaming-0.6b` or `parakeet-tdt_ctc-110m` from [mudler/parakeet-cpp-gguf](https://huggingface.co/mudler/parakeet-cpp-gguf)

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

Put your GGUF models in one folder (default `~/models`, or set `PARAKEET_MODELS_DIR`), then pick one:

```sh
python dictate.py --list                        # the models in the folder
python dictate.py --model nemotron --lang en    # a file name, or any unique part of one (case-insensitive)
python dictate.py --model tdt_ctc-110m-q8
python dictate.py                               # no --model: asks which one (or uses the only one)
```

Paths for each platform (or edit them at the top of `dictate.py`):

```sh
# macOS (libparakeet backend)
export PARAKEET_MODELS_DIR=~/models
export PARAKEET_LIB=~/parakeet.cpp/build-shared/libparakeet.dylib
python dictate.py --model nemotron --lang en
```

```powershell
# Windows (parakeet-server backend)
$env:PARAKEET_MODELS_DIR = "C:\models"
$env:PARAKEET_SERVER = "C:\parakeet.cpp\build\examples\server\Release\parakeet-server.exe"
python dictate.py --model eou
```

| Key | Action |
| --- | --- |
| Hold **F9** (macOS: right **Option**) | Record; release to paste |
| **F8** | Cycle mode: `auto` -> `code` -> `prose` |
| **F10** | Quit (or Ctrl+C) |

On a MacBook the F-keys are media keys unless you hold Fn or turn on "Use F1, F2, etc. keys as standard function keys". Change any key with `PARAKEET_HOTKEY`, `PARAKEET_MODE_KEY` and `PARAKEET_EXIT_KEY` (names such as `f13`, `alt_r`, `cmd_r`).

## Models and backends

`--backend capi|server` (or `PARAKEET_BACKEND`) chooses how the model runs:

| | `capi` (macOS default) | `server` (Windows default) |
| --- | --- | --- |
| How | `libparakeet` loaded in the script via ctypes | `parakeet-server` over HTTP; started for you and stopped on exit |
| Streaming models | decoded **while you speak**: live text, real `<EOU>` events | decoded when you release the key; one full stop is added at the end |
| Needs | a shared build of parakeet.cpp | the `parakeet-server` binary |

Build the shared library once (add the flags you used for your other build, for example `-DPARAKEET_GGML_METAL=ON`):

```sh
cd ~/parakeet.cpp
cmake -B build-shared -DPARAKEET_SHARED=ON
cmake --build build-shared -j
export PARAKEET_LIB=~/parakeet.cpp/build-shared/libparakeet.dylib
```

What each model does with the `capi` backend:

| Model | Behaviour |
| --- | --- |
| `parakeet_realtime_eou_120m-v1` | streams; lowercase, no punctuation; raises `<EOU>` at pauses, which become full stops |
| `nemotron-3.5-asr-streaming-0.6b` | streams; pick the language with `--lang` (`en`, `de`, `es`, `ja-JP`, `auto`) |
| `parakeet-tdt_ctc-110m` | offline: decoded when you release the key; punctuates and capitalises itself |

Models that punctuate and capitalise themselves don't need the extra full stop, and in code mode their punctuation and capitals are removed. With `--backend server`, `--model` can also be a name the server knows (for example `eou-120m`, downloaded on first use). A parakeet-server that is already running keeps the model it was started with.

## Live transcription widget (macOS)

A small floating pill at the bottom centre of the screen shows what is being transcribed while you hold the key, and disappears as the text is pasted. It never takes focus or mouse clicks, so the paste still goes to the app you were typing in.

- With a streaming model on the `capi` backend the pill shows the live text (cleaned by `textfix`, so it matches what will be pasted). With an offline model or the server it shows "Listening..." and then "Transcribing...".
- Turn it off with `--no-widget` or `PARAKEET_WIDGET=0`. Try it on its own with `python widget.py`.
- If the pill can't be created, dictation continues without it.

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

The `parakeet_realtime_eou_120m-v1` model marks the end of an utterance with an `<EOU>` token. With the `capi` backend the script sees these events at your pauses and turns each one into a full stop in prose mode (dropped in code mode; `EOU_IN_PROSE` / `EOU_IN_CODE` in `textfix.py`). parakeet-server decodes offline and doesn't report them, so there the script adds one `<EOU>` when you release the key. An `<EOU>` right after text that already ends in `.`, `?` or `!` adds nothing. You can always say "full stop" or "question mark".

## Configuration

- `dictate.py`: `CODE_APPS`, `PORT` (default 8080), `TAIL_SILENCE`, and the env vars `PARAKEET_MODELS_DIR`, `PARAKEET_MODEL`, `PARAKEET_BACKEND`, `PARAKEET_LIB`, `PARAKEET_SERVER`, `PARAKEET_LANG`, `PARAKEET_WIDGET`, `PARAKEET_HOTKEY`, `PARAKEET_MODE_KEY`, `PARAKEET_EXIT_KEY`, `PARAKEET_MODE`. Command line: `--model`, `--list`, `--backend`, `--lang`, `--no-widget`.
- `textfix.py`: `EOU_IN_PROSE`, `EOU_IN_CODE`, `MAIL_DOMAINS`, `VOCAB` (prose-only word fixes), `PERIOD_BLOCK`, and the `add(...)` / `case(...)` tables for spoken symbols and commands.

## macOS

- **Permissions**: allow the terminal app you run this from (Terminal, iTerm2, VS Code, ...) under System Settings > Privacy & Security: **Microphone**, **Input Monitoring** (hotkeys) and **Accessibility** (paste). Restart the terminal afterwards. No hotkeys means Input Monitoring is missing; text that never appears means Accessibility is missing.
- **Why not pynput**: its keyboard listener aborts the whole process on macOS 26+, so `macos.py` reads key codes from a Quartz event tap and sends Cmd+V with Quartz instead.
- **Self-test**: `python macos.py` prints the keys you press and the frontmost app name. Use it to check permissions and key names, and to see what to add to `CODE_APPS`.
- **Limits**: Cmd+V is sent as key code 9, the V key on QWERTY, AZERTY and QWERTZ layouts (not Dvorak). The Fn/Globe key can't be used as the dictate key.
- **`No module named 'CoreFoundation'` (or `Quartz`)**: pyobjc isn't installed in the environment you ran. Activate it (`conda activate parakeet311`), run `python -m pip install pyobjc-framework-Quartz`, and check with `python -c "import Quartz, CoreFoundation"`.
- **Downloaded binary** instead of a local build: remove the quarantine flag with `xattr -d com.apple.quarantine <file>`.

## Troubleshooting

- **"libparakeet not found"**: build the shared library (see "Models and backends") and set `PARAKEET_LIB`, or run with `--backend server`.
- **"incompatible architecture" when loading libparakeet** (macOS): the library and your Python must both be arm64 (or both x86_64).
- **"No .gguf files in ..."**: put models in that folder or set `PARAKEET_MODELS_DIR`. A `.gguf` that isn't a speech model (VAD, diarization) is refused when loaded.
- **"parakeet-server did not start"** (`server` backend): read `parakeet-server.log`, or run `parakeet-server --model <gguf> --port 8080` by hand. A server alias such as `eou-120m` is downloaded on first use and can exceed the script's 60 s wait; run it by hand once first.
- **Port already in use**: change `PORT`.
- **Nothing is pasted into an admin window** (Windows): run the script as administrator.
- **GPU backend problems**: parakeet.cpp documents `PARAKEET_DEVICE=cpu` to force CPU (documented for its CLI; not verified for the library or the server).

## Files

- `dictate.py`: hotkeys, microphone, model choice, the two backends, paste
- `capi.py`: ctypes wrapper around libparakeet (streaming and offline decoding)
- `widget.py`: macOS only: the floating live-transcription pill (AppKit)
- `macos.py`: macOS only: hotkeys, Cmd+V and frontmost app via Quartz
- `textfix.py`: the text rules (spoken punctuation, symbols, URLs, numbers, case commands)