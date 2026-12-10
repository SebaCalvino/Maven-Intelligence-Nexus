# Maven Intelligence Nexus

**[Abrir la demo interactiva / Open the interactive demo](https://sebacalvino.github.io/Maven-Intelligence-Nexus/)**

Use the link above to try the controls shown in this preview.

[![Screenshot of the simulated Maven desktop across two displays, with Claude and Terminal on the left and Maven, Codex, Chrome and Spotify on the right](docs/preview.png)](https://sebacalvino.github.io/Maven-Intelligence-Nexus/)

The Spanish-language demo shows the unlock, two claps, a confirmation phrase,
and a two-monitor workspace. It uses fictional data and runs entirely in the
browser. It needs no account or microphone.

Maven is an experimental, local-first workspace launcher for Windows and macOS.
Two claps and a recognized phrase open configured destinations. The OS handles
sign-in and unlocking.

## Activation profile

Copy `profile.example.json` to `profile.local.json` and edit the private copy.
`phrases` and `destinations` must be JSON lists, even when they contain only one
entry. `threshold` must be an integer from 1 to 32767. `min_gap`, `max_gap`,
`window` and `cooldown` must be positive numbers, with `min_gap` less than
`max_gap`. Run `launcher.py doctor` after editing to catch incorrect values
before activating the microphone.

`model` names a local Whisper model directory. The example value
`"whisper-tiny"` is relative to this repository; an absolute path such as
`"/Users/alex/models/whisper-tiny"` on macOS or
`"C:\\Models\\whisper-tiny"` in Windows JSON can reuse a model stored elsewhere.
`launcher.py doctor` reports whether the directory exists. It never downloads
model files; follow the setup command below if the directory is missing.

`destinations` accepts `"claude"` for Claude Desktop and ordinary HTTPS URLs,
including paths and query parameters. For example,
`"https://github.com/example/repo?tab=readme"` opens that page after voice
confirmation. HTTP links and URLs containing embedded credentials are rejected.
The example profile includes GitHub Docs so the custom URL behavior is visible
in `demo`; replace it with a destination you trust before launching for real.

For a custom name, set a matching phrase and recognition hint in the profile:

```json
{
  "phrases": ["Orion, estoy listo"],
  "hotword": "Orion"
}
```

The hotword helps the local recognizer hear a name; the complete phrase is still
required to activate. Set `"hotword": null` to disable the hint. Omitting the
key keeps Maven's previous default behavior.

Recognition defaults to Spanish. For an English activation phrase, use matching
profile values:

```json
{
  "phrases": ["Orion, ready"],
  "phrase_aliases": ["Orient ready"],
  "hotword": "Orion",
  "language": "en"
}
```

Set `"language": null` to let Whisper detect the language. Omitting the key
keeps Spanish recognition. The phrase must still match the recognized text.
`phrase_aliases` adds up to 32 alternative transcriptions. Aliases are
accepted under the same activation conditions as the primary phrases. Use
`python launcher.py listen --debug-voice` without `--launch` to check a
transcription without opening apps.
Variants that normalize to the same text as another variant or primary phrase
are rejected.

Use `python launcher.py devices` to list microphone inputs. `--device` accepts
either an index or a unique device name; for example,
`python launcher.py diagnose --device "USB Microphone" --calibrate` and
`python launcher.py listen --device "USB Microphone"`. If several input names
match, use the index shown by `devices` to choose the intended microphone.

## macOS quick start

Use a graphical macOS session and Python 3.12. Open Terminal after unlocking
your Mac and run these commands from the repo root.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n profile.example.json profile.local.json
cp -n workspace.example.json workspace.local.json
python launcher.py demo
python launcher.py demo --workspace
```

Run `python launcher.py doctor` before using the microphone. It checks the
profile and workspace files without opening apps or recording audio.

The demos only print their plan. Edit `profile.local.json` for the activation
phrases and simple destinations. Edit `workspace.local.json` for the workspace
you want to open with `--workspace`. These local files are ignored by Git.

Download the multilingual model once, then identify and calibrate your input.

```sh
python -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-tiny',local_dir='whisper-tiny',allow_patterns=['config.json','model.bin','tokenizer.json','vocabulary.txt'])"
python launcher.py devices
python launcher.py diagnose --device N --calibrate
python launcher.py listen --device N --workspace
```

Replace `N` with the input number from `devices`, or omit `--device N` to use
the default mic. If macOS asks, allow microphone access for Terminal (or your
terminal app) in System Settings → Privacy & Security → Microphone. During
`diagnose`, `Par aceptado` means the clap detector accepted your timing. Use
`--threshold N` with the suggested threshold when needed. Press Ctrl+C to exit.
Clap twice, wait for `Decí la frase`, then say **“Maven, estoy de vuelta.”**
Wait for `Frase confirmada` and the simulated plan. Add `--launch` only when
you're ready to open the apps. Omit `--workspace` to use the simpler
`profile.local.json` destinations. Audio stays in memory and transcription
uses the local model. Use `--debug-voice` in a dry run to see the transcript.

macOS starts listening only when you run the command in an active, unlocked
desktop session. The launcher checks the local graphical session during
capture and exits when it detects a lock or leaves the active session. Restart
it explicitly after unlocking. There is no unlock hook or background install.

| Integration | macOS behavior |
| --- | --- |
| Claude Desktop | Opens Claude. Select Desktop's local sessions in the app. Configured `claude_code` web links open in Chrome. |
| Claude Code in Terminal | Optional. Set `"macos_resume_terminal": true`. It requests up to three recent CLI sessions by default, or the number chosen with `macos_terminal_session_limit`, in Apple Terminal using their original local directories. Install `claude` on PATH, use a POSIX-compatible Terminal shell (such as the default zsh), and approve Terminal automation if macOS asks. Handle Claude sign-in and folder trust in Claude. |
| Codex | `work_chats` entries of the form `https://chatgpt.com/local/<thread-uuid>` request the matching local thread in the installed app. Other supported ChatGPT chat links open in the configured browser. |
| Browser and Maven | `profiles` opens GitHub or X links in the browser selected by `macos_browser_app`. Set `dot_url` to your exact Dot chat URL and use **Iniciar llamada** in the browser. The browser handles sign-in and its own microphone permission. The automatic call extension flow below is for Windows. |
| Spotify and output volume | `spotify_playlist` opens the playlist in the configured browser. Start playback there. To request a system output level, set `"macos_output_volume": 40` (or another integer from 0 to 100). The output device must support system volume control. |
| Displays | Apps open with macOS window placement. Tile them with the window controls on one screen or move them between screens in a two-screen setup. Automatic placement and Accessibility access are omitted in this preview. |

## Windows quick start

Use Windows 11, Python 3.12, and PowerShell. Chrome, Windows Terminal, Claude
Desktop, Claude Code, Codex, and Spotify are optional, depending on what you
want to restore. Install and sign into the apps separately.

On Windows, Maven can find Chrome or Edge installed for all users or only for
the current user in their default installation directories.
Set `"windows_web_browser": "edge"` in `workspace.local.json` to open
`work_chats` web links and `web_links` in Microsoft Edge instead. The default
is `"chrome"`. Dot and the placed GitHub/X profile window still use Chrome;
`launcher.py doctor` reports both browsers when those phases are enabled.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item profile.example.json profile.local.json
Copy-Item workspace.example.json workspace.local.json
.\.venv\Scripts\python.exe launcher.py demo
.\.venv\Scripts\python.exe -m unittest discover -v
```

Run `.\.venv\Scripts\python.exe launcher.py doctor` to validate both local
configuration files and see the Chrome executable Maven found. The command
does not open apps or use the microphone. It also helps diagnose a per-user
Chrome installation before starting the workspace.

The demo does not open apps. Edit the two private JSON copies, not the tracked
examples. Profile settings cover the accepted phrases, clap timing, thresholds
and simple destinations. Workspace settings accept any number of work chats,
Claude Code links and GitHub/X profile URLs, plus an optional Dot chat URL and
Spotify playlist URL. Add general HTTPS pages to `web_links`, such as
`"https://docs.python.org/3/"`. `web_links` opens with the restored workspace;
the activation profile's `destinations` opens after voice confirmation without
`--workspace`. Service-specific URLs are validated against their service and
general links must use HTTPS before launch. Set `"open_claude_desktop": false`
if Claude Desktop is not installed;
`true` opens it, and omitting the key keeps the previous behavior. On Windows,
set `"open_claude_terminal": false` to skip Claude Code in Terminal. On macOS,
`"macos_resume_terminal": true` opts into resuming CLI sessions. Set
`"macos_terminal_session_limit"` from 1 to 10 to choose how many recent
sessions to reopen; the default is 3, and it applies only when resuming is
enabled. To reopen particular local CLI sessions, add their UUIDs in order to
`"macos_cli_sessions"`. Their UUIDs are the `.jsonl` filenames under
`~/.claude/projects/*/`; this list is used only with
`"macos_resume_terminal": true` and replaces the recent-session limit. Missing
IDs are reported and are never replaced with a different session. Select an
installed browser with `"macos_browser_app": "Firefox"` (or
another installed app name). Omitting this key keeps Google Chrome as the
macOS default; the setting changes web links only and does not install a browser.
Use links without query parameters. If you use a Dot, set `"open_dot": true` and replace
`dot_url` with its exact chat URL; otherwise the example keeps it disabled.
`--browser-call` requires `open_dot` to be enabled. On Windows,
`"windows_output_volume": null` keeps the current system volume; set an integer
from 0 to 100 to request a specific level. An omitted key keeps the previous
50% default. For example, a workspace can contain
three chats and three profiles (replace these illustrative links with your own):

```json
{
  "work_chats": [
    "https://chatgpt.com/c/example-one",
    "https://chatgpt.com/c/example-two",
    "https://chatgpt.com/c/example-three"
  ],
  "claude_code": [],
  "profiles": [
    "https://github.com/example-one",
    "https://github.com/example-two",
    "https://x.com/example_three"
  ]
}
```

To switch between workspace files, set `MAVEN_WORKSPACE_CONFIG` before running
the launcher. The path may be absolute or relative to this repository:

```sh
MAVEN_WORKSPACE_CONFIG=team.json python launcher.py doctor
```

In PowerShell, use `$env:MAVEN_WORKSPACE_CONFIG = "team.json"` and then run
`python launcher.py doctor` or `python restore_workspace.py`. An explicitly
selected file must exist; a missing path reports an error. Without this
variable, Maven reads `workspace.local.json` as before.

Windows accepts a mix of local Codex threads and web chats in `work_chats`:

```json
{
  "work_chats": [
    "https://chatgpt.com/local/00000000-0000-4000-8000-000000000001",
    "https://chatgpt.com/local/00000000-0000-4000-8000-000000000002",
    "https://chatgpt.com/c/example-web-chat"
  ]
}
```

Windows requests each listed local Codex thread in order and opens the web links
in Chrome. A local URL needs the UUID of a real, non-archived Codex Desktop
thread; an unknown ID reports an error instead of opening a different chat.
macOS also requests each configured local thread separately.

The full workspace currently discovers locally available Claude Desktop and
Claude Code sessions; the presence of a Claude link is not a promise that a
web session can be restored. Keep any app sign-in or folder trust prompt manual.

## Set up the microphone

From the repo root, download the multilingual speech model once. Recognition
then uses the local files; audio is processed in memory.

```powershell
.\.venv\Scripts\python.exe -c "from huggingface_hub import snapshot_download; snapshot_download('Systran/faster-whisper-tiny',local_dir='whisper-tiny',allow_patterns=['config.json','model.bin','tokenizer.json','vocabulary.txt'])"
.\.venv\Scripts\python.exe launcher.py devices
.\.venv\Scripts\python.exe launcher.py diagnose --calibrate
.\.venv\Scripts\python.exe launcher.py listen --workspace
```

Clap twice, wait for the cue, then say “Maven, estoy de vuelta.” If the default
input is silent, use `--device N` for both calibration and listening. If claps
are missed, calibrate, then try `--threshold N` with the reported value.
If the cue appears but voice confirmation fails, use `--debug-voice` with no
`--launch` to see the local transcription. Don't share it if it contains
anything private. Test one clap, two claps without speech, and a wrong phrase
before enabling live mode. Add `--launch` only after the dry run works.

## Workspace and Windows unlock

```powershell
.\.venv\Scripts\python.exe restore_workspace.py
.\maven-on-unlock.ps1 -Demo
.\maven-on-unlock.ps1 -Launch
```

The first two commands show the plan. The last applies it on the next normal
Windows unlock while the PowerShell process is open; it is **not** gated on
claps. Ctrl+C stops that listener. For a voice-gated unlock test, run
`.\.venv\Scripts\python.exe test_unlock_call.py --workspace --timeout 120`,
then lock and unlock Windows normally. Read the printed instructions before
adding `--launch`. `unlock_trial.py` is an experimental Intel WASAPI test,
not a portable installer or an always-on background service.

The two-monitor layout puts Claude Desktop and Claude Code terminal on the
main display, with the Dot, Codex and Chrome on the second. One monitor has
a simpler layout. This places windows; it does not create native Snap Groups.
Windows resumes the most recent verifiable Claude Code CLI session by default.
To choose one, set `"windows_claude_cli_session"` to its UUID from a `.jsonl`
filename under `~/.claude/projects/*/`. Set it to `null` to use the recent
session again. An unknown ID reports an error instead of resuming another chat.
`"windows_claude_desktop_session"` similarly selects a specific Claude Desktop
conversation by its local `.jsonl` UUID. Leave it as `null` for the most recent
verifiable Desktop conversation. A missing ID reports an error instead of
opening another conversation.
Run `python restore_workspace.py` to see the detected display names. To pick
which two are used, set `"windows_primary_display": "DISPLAY2"` and
`"windows_secondary_display": "DISPLAY1"` in `workspace.local.json`, using
the names your simulation printed. Leave either key as `null` for automatic
selection.

## Optional: Spotify desktop

Set `spotify_playlist` to your own playlist, sign into Spotify desktop, and
register the loopback redirect `http://127.0.0.1:8765/callback` in your Spotify
developer app. Run `python spotify_nexus.py --authorize --device "DEVICE NAME"`
with the venv's Python. Enter the client ID, not a client secret. The app
requests playback permissions via PKCE and stores credentials encrypted with
Windows DPAPI in the current user's local app data. Playback support depends
on the Spotify account and the desktop device being available.

## Optional: explicitly opt into the Dot call

Copy `maven-dot-extension/manifest.example.json` to `manifest.json` and
`settings.example.js` to `settings.js` in the extension directory. Replace
the manifest's placeholder with only your own exact Dot chat path. Set the
same exact URL in `settings.js` and in `workspace.local.json`. Generate a
unique key locally with `python -c "import secrets; print(secrets.token_hex(32))"`.
Put it in `settings.js` as `key` and in `workspace.local.json` as
`browser_call_key`. Keep both private. In Chrome, load that folder as an
unpacked extension in only the profile where you use the Dot. Test
`.\maven-on-unlock.ps1 -Demo -OnlyCall`, then opt in with
`.\maven-on-unlock.ps1 -Launch -OnlyCall`. Only grant microphone access
to the expected origin. Remove the extension or disable the unlock listener
to stop. The site's controls and microphone prompts may require manual action.

## Demo hosting

Open `docs/index.html` locally to run the same demo without a server. GitHub
Pages publishes the root of the `gh-pages` branch, which contains only the
static files from `docs/`. To publish updates, split the updated `docs/`
directory with `git subtree split --prefix=docs HEAD` and push the resulting
commit to `gh-pages`.

## Status and license

This is a preview. Automated tests and simulations don't validate every
device, app version, live voice trigger, or real call after unlocking. No
personal profiles, session logs, configured extension, model weights, or
tokens are included. Review local configuration before sharing logs.

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Inspired by
[OpenJarvis](https://github.com/open-jarvis/OpenJarvis); this repository
contains the standalone launcher for Windows and macOS.
