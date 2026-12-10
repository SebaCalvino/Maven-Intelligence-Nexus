# Maven Intelligence Nexus

An experimental, local-first workspace launcher for Windows. After a deliberate
two-clap and voice trigger, it can open or restore configured applications and
arrange them across one or two displays. Windows itself always handles sign-in
and unlocking; Maven never enters a password or bypasses a locked desktop.

## Quick start

Use Windows 11, Python 3.12, and PowerShell. Chrome, Windows Terminal, Claude
Desktop, Claude Code, Codex, and Spotify are optional, depending on what you
want to restore. Install and sign into the apps separately.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item profile.example.json profile.local.json
Copy-Item workspace.example.json workspace.local.json
.\.venv\Scripts\python.exe launcher.py demo
.\.venv\Scripts\python.exe -m unittest discover -v
```

The demo does not open apps. Edit the two private JSON copies, not the tracked
examples. Profile settings cover the accepted phrases, clap timing, thresholds
and simple destinations. Workspace settings hold up to two work chats, up to
three Claude links, up to two GitHub/X profile URLs, an optional Dot chat URL,
and an optional Spotify playlist URL. Use links without query parameters.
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

## Status and license

This is a preview. Automated tests and simulations don't validate every
device, app version, live voice trigger, or real call after unlocking. No
personal profiles, session logs, configured extension, model weights, or
tokens are included. Review local configuration before sharing logs.

Apache-2.0. See [LICENSE](LICENSE) and [NOTICE](NOTICE). Inspired by
[OpenJarvis](https://github.com/open-jarvis/OpenJarvis); this repository
contains the standalone Windows launcher.
