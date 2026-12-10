"""Shared validation and local session discovery for workspace launchers."""
import json
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from uuid import UUID

ROOT = Path(__file__).resolve().parent
DOT_URL = "https://chatgpt.com/dots"
DOT_CHAT = r"https://chatgpt\.com/dots/[a-zA-Z0-9~-]+"
CHAT_URL = r"https://chatgpt\.com/(?:local/|c/|g/g-p-[a-zA-Z0-9-]+/c/)[a-zA-Z0-9-]+"
CLAUDE_URL = r"https://claude\.ai/code/(?:session_|cse_)[a-zA-Z0-9_-]+"
SPOTIFY_URL = r"https://open\.spotify\.com/playlist/([a-zA-Z0-9]+)"
PROFILE_URL = r"https://(?:github\.com/[A-Za-z0-9-]+|x\.com/[A-Za-z0-9_]+)"


def https_destination_host(url):
    """Return the host of a user-selected HTTPS page, without fetching it."""
    if not isinstance(url, str) or len(url) > 2048 or any(
        ord(char) < 33 or char == "\\" for char in url
    ):
        raise ValueError("El enlace debe ser una URL HTTPS válida.")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise ValueError("El enlace debe ser una URL HTTPS válida.") from exc
    if parts.scheme != "https" or not parts.hostname or "@" in parts.netloc or port == 0:
        raise ValueError("El enlace debe ser una URL HTTPS válida.")
    return parts.hostname


def workspace_settings():
    selected = os.environ.get("MAVEN_WORKSPACE_CONFIG")
    if selected is not None and not selected.strip():
        raise ValueError("MAVEN_WORKSPACE_CONFIG requiere una ruta de archivo.")
    path = Path(selected).expanduser() if selected is not None else ROOT / "workspace.local.json"
    if not path.is_absolute():
        path = ROOT / path
    if selected is not None and not path.is_file():
        raise FileNotFoundError(f"No se encontró el workspace configurado: {path}")
    config = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    return validate_workspace_config(config)


def validate_workspace_config(config):
    if not isinstance(config, dict):
        raise ValueError("workspace.local.json debe contener un objeto JSON.")
    if not isinstance(config.get("open_claude_desktop", True), bool):
        raise ValueError("open_claude_desktop debe ser true o false.")
    if not isinstance(config.get("open_claude_terminal", True), bool):
        raise ValueError("open_claude_terminal debe ser true o false.")
    if not isinstance(config.get("open_dot", True), bool):
        raise ValueError("open_dot debe ser true o false.")
    if config.get("windows_web_browser", "chrome") not in ("chrome", "edge"):
        raise ValueError("windows_web_browser debe ser chrome o edge.")
    for key in ("windows_claude_cli_session", "windows_claude_desktop_session"):
        selected = config.get(key)
        if selected is not None:
            if not isinstance(selected, str):
                raise ValueError(f"{key} debe ser un ID UUID o null.")
            try:
                UUID(selected)
            except ValueError as exc:
                raise ValueError(f"{key} debe ser un ID UUID o null.") from exc
    volume = config.get("windows_output_volume", 50)
    if volume is not None and (type(volume) is not int or not 0 <= volume <= 100):
        raise ValueError("windows_output_volume debe ser null o un entero de 0 a 100.")
    for key in ("windows_primary_display", "windows_secondary_display"):
        display = config.get(key)
        if display is not None and (not isinstance(display, str) or not display.strip()
                                    or any(ord(char) < 32 for char in display)):
            raise ValueError(f"{key} debe ser el nombre de un monitor o null.")
    if config.get("windows_primary_display") and (config.get("windows_primary_display") ==
                                                    config.get("windows_secondary_display")):
        raise ValueError("Los monitores principal y secundario deben ser distintos.")
    for key, pattern in (
        ("work_chats", CHAT_URL), ("claude_code", CLAUDE_URL), ("profiles", PROFILE_URL),
    ):
        urls = config.get(key, [])
        if not isinstance(urls, list) or any(
            not isinstance(url, str) or not re.fullmatch(pattern, url) for url in urls
        ):
            raise ValueError(f"Revisá {key} en workspace.local.json.")
    for url in config.get("work_chats", []):
        if url.startswith("https://chatgpt.com/local/"):
            try:
                UUID(url.rsplit("/", 1)[1])
            except ValueError as exc:
                raise ValueError("El chat local de Codex requiere un ID de hilo UUID.") from exc
    links = config.get("web_links", [])
    if not isinstance(links, list):
        raise ValueError("web_links debe ser una lista de URLs HTTPS.")
    for url in links:
        https_destination_host(url)
    playlist = config.get("spotify_playlist", "")
    if playlist and (not isinstance(playlist, str) or not re.fullmatch(SPOTIFY_URL, playlist)):
        raise ValueError("Usá el enlace de la playlist de Spotify sin parámetros.")
    dot_url = config.get("dot_url", DOT_URL)
    if dot_url != DOT_URL and (not isinstance(dot_url, str) or not re.fullmatch(DOT_CHAT, dot_url)):
        raise ValueError("El enlace de tu Dot debe apuntar a chatgpt.com/dots.")
    return config


def split_work_chats(chats):
    """Separate installed-app threads from links that belong in a browser."""
    local = [url for url in chats if url.startswith("https://chatgpt.com/local/")]
    web = [url for url in chats if not url.startswith("https://chatgpt.com/local/")]
    return local, web


def recent_claude_sessions(projects, limit=3, *, entrypoint=None, exclude=(), include=()):
    sessions = []
    candidates = sorted(
        projects.glob("*/*.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    seen = set(exclude)
    selected = set(include)
    for candidate in candidates:
        try:
            session_id = str(UUID(candidate.stem))
        except ValueError:
            continue
        if session_id in seen:
            continue
        if selected and session_id not in selected:
            continue
        try:
            with candidate.open(encoding="utf-8") as entries:
                for line_number, line in enumerate(entries):
                    if line_number >= 100:
                        break
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if entrypoint and entry.get("entrypoint") != entrypoint:
                        if entry.get("entrypoint") in ("cli", "claude-desktop"):
                            break
                        continue
                    cwd = entry.get("cwd")
                    if isinstance(cwd, str) and Path(cwd).is_absolute() and Path(cwd).is_dir():
                        seen.add(session_id)
                        sessions.append((session_id, Path(cwd)))
                        break
        except OSError:
            continue
        if len(sessions) == limit:
            break
    return sessions
