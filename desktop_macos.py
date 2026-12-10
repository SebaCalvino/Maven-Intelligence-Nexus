"""macOS desktop actions for Maven, using fixed executables and validated destinations."""
from dataclasses import dataclass
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
from uuid import UUID

from workspace_common import DOT_URL, recent_claude_sessions, workspace_settings

OPEN = "/usr/bin/open"
OSASCRIPT = "/usr/bin/osascript"
CHROME = "Google Chrome"

TERMINAL_SCRIPT = """
on run argv
    set resumeCommand to item 1 of argv
    tell application "Terminal"
        activate
        do script resumeCommand
    end tell
end run
"""


@dataclass(frozen=True)
class Action:
    label: str
    argv: tuple[str, ...]


def session_ready(info, console_key, login_key):
    # Quartz normally omits the lock flag on an unlocked desktop.
    return bool(info and info.get(console_key) and info.get(login_key)
                and not info.get("CGSSessionScreenIsLocked", False))


def require_unlocked():
    from Quartz import CGSessionCopyCurrentDictionary

    if not session_ready(CGSessionCopyCurrentDictionary(),
                         "kCGSessionOnConsoleKey", "kCGSessionLoginDoneKey"):
        raise RuntimeError("La sesión gráfica de macOS está bloqueada o inactiva. "
                           "Abrí el lanzador otra vez desde una sesión desbloqueada.")


def destination_argv(uri):
    if uri == "claude://":
        return (OPEN, "-a", "Claude")
    return (OPEN, uri)


def browser_action(label, url, app):
    return Action(label, (OPEN, "-a", app, url))


def terminal_resume_argv(executable, session_id, cwd):
    command = f"cd {shlex.quote(str(cwd))} && {shlex.join((executable, '--resume', session_id))}"
    return (OSASCRIPT, "-e", TERMINAL_SCRIPT, "--", command)


def terminal_session_limit(config):
    limit = config.get("macos_terminal_session_limit", 3)
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("macos_terminal_session_limit debe ser un entero de 1 a 10.")
    return limit


def selected_terminal_sessions(config):
    ids = config.get("macos_cli_sessions", [])
    if not isinstance(ids, list) or any(not isinstance(value, str) for value in ids):
        raise ValueError("macos_cli_sessions debe ser una lista de IDs de sesión.")
    try:
        normalized = [str(UUID(value)) for value in ids]
    except ValueError as exc:
        raise ValueError("macos_cli_sessions requiere IDs UUID válidos.") from exc
    if len(set(normalized)) != len(normalized) or len(normalized) > 10:
        raise ValueError("macos_cli_sessions acepta hasta diez IDs distintos.")
    return normalized


def workspace_plan(config):
    volume = config.get("macos_output_volume")
    if volume is not None and (type(volume) is not int or not 0 <= volume <= 100):
        raise ValueError("macos_output_volume debe ser un entero entre 0 y 100.")
    resume_terminal = config.get("macos_resume_terminal", False)
    if not isinstance(resume_terminal, bool):
        raise ValueError("macos_resume_terminal debe ser true o false.")
    terminal_session_limit(config)
    selected_terminal_sessions(config)
    browser_app = config.get("macos_browser_app", CHROME)
    if not isinstance(browser_app, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}", browser_app):
        raise ValueError("macos_browser_app debe ser el nombre de una aplicación instalada.")

    actions = [Action("Claude Desktop", (OPEN, "-a", "Claude"))] if config.get("open_claude_desktop", True) else []
    if volume is not None:
        actions.insert(0, Action(f"Volumen de salida al {volume} %",
                                 (OSASCRIPT, "-e", f"set volume output volume {volume}")))
    for index, url in enumerate(config.get("work_chats", []), 1):
        if url.startswith("https://chatgpt.com/local/"):
            try:
                thread = UUID(url.rsplit("/", 1)[1])
            except ValueError as exc:
                raise ValueError("El chat local de Codex requiere un ID de hilo UUID.") from exc
            actions.append(Action(f"Hilo local {index} de Codex", (OPEN, f"codex://threads/{thread}")))
        else:
            actions.append(browser_action(f"Chat de trabajo {index}", url, browser_app))
    for url in config.get("claude_code", []):
        actions.append(browser_action("Sesión web de Claude Code", url, browser_app))
    for url in config.get("profiles", []):
        actions.append(browser_action("Perfil de GitHub o X", url, browser_app))
    for url in config.get("web_links", []):
        actions.append(browser_action("Enlace web del espacio de trabajo", url, browser_app))
    if config.get("spotify_playlist"):
        actions.append(browser_action("Playlist de Spotify (reproducción manual)", config["spotify_playlist"], browser_app))
    if config.get("open_dot", True) and config.get("dot_url", DOT_URL) != DOT_URL:
        actions.append(browser_action("Chat de tu Dot (iniciar llamada desde el navegador)", config["dot_url"], browser_app))
    return actions, resume_terminal


def run_action(action):
    require_unlocked()
    try:
        subprocess.run(action.argv, check=True, timeout=15, capture_output=True)
    except (OSError, subprocess.SubprocessError) as exc:
        # subprocess exceptions may contain full arguments with private links or local paths.
        print(f"{action.label}: macOS no confirmó la solicitud ({type(exc).__name__}).",
              file=sys.stderr)
    else:
        print(f"{action.label}: apertura solicitada.", flush=True)


def restore_workspace(live):
    config = workspace_settings()
    actions, resume_terminal = workspace_plan(config)
    limit = terminal_session_limit(config)
    selected_ids = selected_terminal_sessions(config)
    if not live:
        for action in actions:
            print(f"Simulación: {action.label}")
        if resume_terminal:
            detail = f"{len(selected_ids)} sesiones elegidas" if selected_ids else f"hasta {limit} recientes"
            print(f"Simulación: reanudar {detail} de Claude Code en Terminal")
        return

    require_unlocked()
    for action in actions:
        run_action(action)
    if resume_terminal:
        executable = shutil.which("claude")
        if not executable:
            print("Claude Code: falta claude en PATH.", file=sys.stderr)
            return
        sessions = recent_claude_sessions(Path.home() / ".claude" / "projects",
                                         limit=len(selected_ids) if selected_ids else limit,
                                         entrypoint="cli", include=selected_ids)
        if selected_ids:
            by_id = {session_id: cwd for session_id, cwd in sessions}
            for missing in (session_id for session_id in selected_ids if session_id not in by_id):
                print(f"Claude Code: no se encontró la sesión local {missing}.", file=sys.stderr)
            sessions = [(session_id, by_id[session_id]) for session_id in selected_ids if session_id in by_id]
        if not sessions:
            print("Claude Code: no se encontraron sesiones locales de la CLI.", file=sys.stderr)
        for index, (session_id, cwd) in enumerate(sessions, 1):
            run_action(Action(f"Claude Code terminal {index}",
                              terminal_resume_argv(executable, session_id, cwd)))
