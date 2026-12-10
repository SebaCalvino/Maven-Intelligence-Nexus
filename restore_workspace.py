"""Restaura el espacio de trabajo de Maven Intelligence Nexus tras una activación autorizada."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import ctypes as ct
from ctypes import wintypes as win
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
from datetime import datetime
import secrets
import shutil
import subprocess
import sys
import time
from uuid import UUID

ROOT = Path(__file__).resolve().parent
DOT_URL = "https://chatgpt.com/dots"
DOT_CHAT = r"https://chatgpt\.com/dots/[a-zA-Z0-9~-]+"
CHAT_URL = r"https://chatgpt\.com/(?:local/|c/|g/g-p-[a-zA-Z0-9-]+/c/)[a-zA-Z0-9-]+"
CLAUDE_URL = r"https://claude\.ai/code/(?:session_|cse_)[a-zA-Z0-9_-]+"
SPOTIFY_URL = r"https://open\.spotify\.com/playlist/([a-zA-Z0-9]+)"
PROFILE_URL = r"https://(?:github\.com/[A-Za-z0-9-]+|x\.com/[A-Za-z0-9_]+)"


def workspace_settings():
    path = ROOT / "workspace.local.json"
    config = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    for key, limit, pattern in (
        ("work_chats", 2, CHAT_URL), ("claude_code", 3, CLAUDE_URL), ("profiles", 2, PROFILE_URL),
    ):
        urls = config.get(key, [])
        if not isinstance(urls, list) or len(urls) > limit or any(
            not isinstance(url, str) or not re.fullmatch(pattern, url) for url in urls
        ):
            raise ValueError(f"Revisá {key} en workspace.local.json.")
    playlist = config.get("spotify_playlist", "")
    if playlist and (not isinstance(playlist, str) or not re.fullmatch(SPOTIFY_URL, playlist)):
        raise ValueError("Usá el enlace de la playlist de Spotify sin parámetros.")
    dot_url = config.get("dot_url", DOT_URL)
    if dot_url != DOT_URL and (not isinstance(dot_url, str) or not re.fullmatch(DOT_CHAT, dot_url)):
        raise ValueError("El enlace de tu Dot debe apuntar a chatgpt.com/dots.")
    return config


def browser_action_url(url, action, key):
    if url == DOT_URL or not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("Falta la configuración privada de la extensión de Maven.")
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    message = f"{action}|{url}|{timestamp}|{nonce}".encode()
    signature = hmac.digest(bytes.fromhex(key), message, "sha256").hex()
    return f"{url}#maven-{action}={timestamp}.{nonce}.{signature}"


def recent_claude_sessions(projects, limit=3, *, entrypoint=None, exclude=()):
    sessions = []
    candidates = sorted(
        projects.glob("*/*.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    seen = set(exclude)
    for candidate in candidates:
        try:
            session_id = str(UUID(candidate.stem))
        except ValueError:
            continue
        if session_id in seen:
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


class MonitorInfo(ct.Structure):
    _fields_ = [
        ("size", win.DWORD), ("monitor", win.RECT), ("work", win.RECT),
        ("flags", win.DWORD), ("device", win.WCHAR * 32),
    ]


def monitor_areas(*, primary_first=False):
    user = ct.WinDLL("user32", use_last_error=True)
    user.SetProcessDpiAwarenessContext.argtypes = [ct.c_void_p]
    user.SetProcessDpiAwarenessContext(ct.c_void_p(-4))
    callback_type = ct.WINFUNCTYPE(win.BOOL, win.HANDLE, win.HDC, ct.POINTER(win.RECT), win.LPARAM)
    user.GetMonitorInfoW.argtypes = [win.HANDLE, ct.POINTER(MonitorInfo)]
    user.EnumDisplayMonitors.argtypes = [win.HDC, ct.POINTER(win.RECT), callback_type, win.LPARAM]
    displays = {}
    primary = None

    @callback_type
    def collect(handle, dc, rect, params):
        nonlocal primary
        info = MonitorInfo()
        info.size = ct.sizeof(info)
        if user.GetMonitorInfoW(handle, ct.byref(info)):
            work = info.work
            device = info.device.rsplit(chr(92), 1)[-1]
            displays[device] = (work.left, work.top, work.right - work.left, work.bottom - work.top)
            if info.flags & 1:
                primary = device
        return True

    if not user.EnumDisplayMonitors(None, None, collect, 0):
        raise ct.WinError(ct.get_last_error())
    if primary_first and primary:
        return {primary: displays[primary], **{
            name: area for name, area in displays.items() if name != primary
        }}
    return displays


def monitor_area(device):
    return monitor_areas().get(device)


def work_layout(area):
    if area is None:
        return (None, None, None)
    x, y, width, height = area
    left = width // 2
    top = height // 2
    return (
        (x, y, left, height),
        (x + left, y, width - left, top),
        (x + left, y + top, width - left, height - top),
    )


def app_windows(*process_names, classes=None, title=None):
    import psutil

    allowed = {name.casefold() for name in process_names}

    user = ct.WinDLL("user32", use_last_error=True)
    callback_type = ct.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
    user.EnumWindows.argtypes = [callback_type, win.LPARAM]
    user.IsWindowVisible.argtypes = [win.HWND]
    user.GetClassNameW.argtypes = [win.HWND, win.LPWSTR, ct.c_int]
    user.GetWindowThreadProcessId.argtypes = [win.HWND, ct.POINTER(win.DWORD)]
    user.GetWindow.argtypes = [win.HWND, win.UINT]
    user.GetWindow.restype = win.HWND
    user.GetWindowTextW.argtypes = [win.HWND, win.LPWSTR, ct.c_int]
    user.GetWindowRect.argtypes = [win.HWND, ct.POINTER(win.RECT)]
    windows = set()

    @callback_type
    def collect(handle, params):
        class_name = ct.create_unicode_buffer(64)
        if user.IsWindowVisible(handle) and user.GetClassNameW(handle, class_name, len(class_name)):
            if class_name.value in ("Chrome_WidgetWin_1", "Chrome_WidgetWin_0", "CASCADIA_HOSTING_WINDOW_CLASS") or not allowed.intersection({"chrome.exe", "codex.exe", "chatgpt.exe"}):
                pid = win.DWORD()
                user.GetWindowThreadProcessId(handle, ct.byref(pid))
                try:
                    process_name = psutil.Process(pid.value).name()
                except (psutil.Error, OSError):
                    process_name = ""
                if process_name.casefold() not in allowed:
                    return True
                if classes is not None:
                    bounds = win.RECT()
                    if (class_name.value not in classes or user.GetWindow(handle, 4)
                            or not user.GetWindowRect(handle, ct.byref(bounds))
                            or bounds.right - bounds.left < 240
                            or bounds.bottom - bounds.top < 140):
                        return True
                if title is not None:
                    value = ct.create_unicode_buffer(512)
                    user.GetWindowTextW(handle, value, len(value))
                    if title.casefold() not in value.value.casefold():
                        return True
                windows.add(handle)
        return True

    user.EnumWindows(collect, 0)
    return windows


def chrome_path():
    chrome = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe"
    if not chrome.is_file():
        raise FileNotFoundError("No se encontró Google Chrome.")
    return chrome


def frame_aligned_placement(area, outer, visible):
    """Convert target visible bounds to the outer window bounds Windows expects."""
    x, y, width, height = area
    left, top, right, bottom = (
        visible[0] - outer[0], visible[1] - outer[1],
        outer[2] - visible[2], outer[3] - visible[3],
    )
    if any(not -64 <= edge <= 64 for edge in (left, top, right, bottom)):
        return area
    return x - left, y - top, width + left + right, height + top + bottom


def position_window(handle, area):
    if area is None:
        return
    user = ct.WinDLL("user32", use_last_error=True)
    dwm = ct.WinDLL("dwmapi", use_last_error=True)
    user.ShowWindow.argtypes = [win.HWND, ct.c_int]
    user.IsZoomed.argtypes = [win.HWND]
    user.IsIconic.argtypes = [win.HWND]
    user.GetWindowRect.argtypes = [win.HWND, ct.POINTER(win.RECT)]
    user.MoveWindow.argtypes = [win.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, win.BOOL]
    dwm.DwmGetWindowAttribute.argtypes = [win.HWND, win.DWORD, ct.c_void_p, win.DWORD]
    dwm.DwmGetWindowAttribute.restype = ct.c_long
    dwm.DwmFlush.argtypes = []

    def snapshot():
        outer, visible = win.RECT(), win.RECT()
        if not user.GetWindowRect(handle, ct.byref(outer)):
            return None
        if dwm.DwmGetWindowAttribute(handle, 9, ct.byref(visible), ct.sizeof(visible)) != 0:
            return None
        return tuple((r.left, r.top, r.right, r.bottom) for r in (outer, visible))

    if user.IsZoomed(handle) or user.IsIconic(handle):
        user.ShowWindow(handle, 9)
    if not user.MoveWindow(handle, *area, True):
        print("Windows no pudo mover una ventana.")
        return
    for _ in range(2):
        dwm.DwmFlush()
        bounds = snapshot()
        if not bounds:
            return
        outer, visible = bounds
        expected = area[0], area[1], area[0] + area[2], area[1] + area[3]
        if all(abs(actual - target) <= 1 for actual, target in zip(visible, expected)):
            return
        adjusted = frame_aligned_placement(area, outer, visible)
        current = outer[0], outer[1], outer[2] - outer[0], outer[3] - outer[1]
        if adjusted == current or not user.MoveWindow(handle, *adjusted, True):
            break
    dwm.DwmFlush()
    bounds = snapshot()
    if bounds and any(abs(actual - target) > 2 for actual, target in zip(bounds[1], expected)):
        print("Una ventana no pudo encajar exactamente en su espacio.")


def open_browser_window(url, area, *, profile=None, position_by_marker=False):
    chrome = chrome_path()
    profile_args = [f"--profile-directory={profile}"] if profile else []
    if area is None:
        subprocess.Popen([str(chrome), *profile_args, "--new-window", url])
        return
    existing = set() if position_by_marker else app_windows("chrome.exe")
    x, y, width, height = area
    subprocess.Popen([str(chrome), *profile_args, f"--app={url}", f"--window-position={x},{y}",
                      f"--window-size={width},{height}"])
    if position_by_marker:
        return
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        new_windows = app_windows("chrome.exe") - existing
        if len(new_windows) == 1:
            time.sleep(0.25)
            if app_windows("chrome.exe") - existing == new_windows:
                position_window(next(iter(new_windows)), area)
                return
            break
        if len(new_windows) > 1:
            break
        time.sleep(0.1)
    print("La ventana se abrió. No se pudo confirmar su ubicación.")


def latest_codex():
    db_path = Path.home() / ".codex" / "state_5.sqlite"
    with sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=2) as db:
        row = db.execute("""SELECT id, coalesce(nullif(name,''),title) FROM threads
            WHERE archived=0 AND (has_user_event=1 OR length(trim(first_user_message))>0)
            AND originator IN ('Codex Desktop','codex_work_desktop')
            AND (thread_source IS NULL OR thread_source='user')
            ORDER BY coalesce(recency_at_ms,updated_at_ms,updated_at*1000) DESC LIMIT 1""").fetchone()
    if not row or not row[1]:
        raise RuntimeError("Falta un hilo reciente verificable en Codex.")
    return UUID(row[0]), row[1]


def restore_codex(area):
    ident, title = latest_codex()
    if not select_session(title, "Codex", probe=True):
        os.startfile(f"codex://threads/{ident}")
        select_session(title, "Codex")
    arrange_unique(area, "codex.exe")
    return f"Hilo solicitado {ident}; titulo visible verificado."


def set_volume():
    from pycaw.pycaw import AudioUtilities
    AudioUtilities.GetSpeakers().EndpointVolume.SetMasterVolumeLevelScalar(0.5, None)


def claude_cli():
    exe = shutil.which("claude.exe")
    if not exe:
        raise FileNotFoundError("Claude Code CLI no está en PATH.")
    return exe


def live_claude_entrypoint(session_id):
    import psutil

    for path in (Path.home() / ".claude" / "sessions").glob("*.json"):
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            if item.get("sessionId") != session_id or item.get("pid") != int(path.stem):
                continue
            if psutil.Process(item["pid"]).name().casefold() in ("claude.exe", "node.exe"):
                return item.get("entrypoint")
        except (OSError, ValueError, TypeError, psutil.Error):
            continue
    return None


def latest_claude(projects, source):
    latest = None
    paths = sorted(projects.glob("*/*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in paths:
        try:
            if latest and path.stat().st_mtime < latest[0] - 1:
                break
            ident = str(UUID(path.stem))
            title = ""
            last = None
            with path.open(encoding="utf-8") as entries:
                for line in entries:
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if entry.get("type") == "custom-title":
                        title = entry.get("customTitle") or title
                    if (entry.get("entrypoint") != source or entry.get("type") != "user"
                            or entry.get("isMeta") or entry.get("isSidechain")):
                        continue
                    content = entry.get("message", {}).get("content")
                    if isinstance(content, list):
                        content = next((x.get("text") for x in content if isinstance(x, dict)
                                        and x.get("type") == "text"), None)
                    if not isinstance(content, str) or not content.strip() or content.startswith("<"):
                        continue
                    if entry.get("cwd"):
                        stamp = datetime.fromisoformat(entry["timestamp"].replace("Z","+00:00")).timestamp()
                        if not last or stamp > last[0]:
                            last = stamp, Path(entry["cwd"])
            if last and (not latest or last[0] > latest[0]):
                latest = last[0], ident, last[1], title
        except (OSError, ValueError, KeyError):
            continue
    if not latest:
        raise RuntimeError(f"Sin conversacion verificable de {source}.")
    return latest[1:]


def select_session(title, app, probe=False):
    if not title:
        raise RuntimeError(f"Sin titulo verificable para {app}.")
    env = dict(os.environ, MAVEN_DESKTOP_SESSION_TITLE=title, MAVEN_SESSION_APP=app,
               MAVEN_SESSION_PROBE=str(int(probe)))
    result = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                             str(ROOT / "select-desktop-session.ps1")], env=env, timeout=20,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode and not probe:
        raise RuntimeError(f"{app}: la conversacion solicitada no se pudo verificar.")
    return result.returncode == 0


def open_terminal(session):
    import psutil

    session_id, cwd = session
    if live_claude_entrypoint(session_id):
        return "ya abierta; se conserva sin duplicarla."
    for process in psutil.process_iter(["name", "cmdline"], ad_value=None):
        command = process.info["cmdline"] or []
        if (process.info["name"] or "").casefold() == "claude.exe" and any(
            flag == "--resume" and value == session_id
            for flag, value in zip(command, command[1:])
        ):
            return "ya abierta en terminal; se conserva."
    claude = claude_cli()
    terminal = shutil.which("wt.exe")
    if terminal:
        subprocess.Popen([terminal, "-w", "Maven-Claude", "new-tab", "-d", str(cwd),
                          "--title", "Maven Claude Code", "--suppressApplicationTitle",
                          claude, "--resume", session_id], cwd=cwd)
    else:
        subprocess.Popen([claude, "--resume", session_id], cwd=cwd,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
    return "reapertura solicitada; si aparece Quick Safety Check, revisa la carpeta indicada."


def arrange_claude_desktop(area):
    if area is None:
        return
    deadline = time.monotonic() + 7
    appeared = {}
    while time.monotonic() < deadline:
        for handle in app_windows("claude.exe", classes={"Chrome_WidgetWin_1"}):
            first_seen = appeared.setdefault(handle, time.monotonic())
            if time.monotonic() - first_seen >= 0.4:
                position_window(handle, area)
                return "ventana principal de Claude Desktop colocada."
        time.sleep(0.1)
    if not appeared:
        raise RuntimeError("No se identifico una ventana principal de Claude Desktop.")
    return "ventanas principales de Claude Desktop colocadas en el monitor externo."


def arrange_claude_terminal(area, *, reused=False):
    if area is None:
        return
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        windows = app_windows("windowsterminal.exe", title="Maven Claude Code")
        if len(windows) == 1:
            position_window(next(iter(windows)), area)
            return "ventana de Maven Claude Code colocada."
        if reused:
            # Existing CLI sessions may be in an unmarked Terminal window.
            windows = app_windows("windowsterminal.exe", title="Claude Code")
            if len(windows) == 1:
                position_window(next(iter(windows)), area)
                return "ventana existente de Claude Code colocada."
        time.sleep(0.2)
    return "no se identifico la ventana de Claude Code; no se movieron otras terminales."


def arrange_unique(area, *names, send_to_back=False):
    if area is None:
        return
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        windows = app_windows(*names)
        if len(windows) == 1:
            handle = next(iter(windows))
            position_window(handle, area)
            if send_to_back:
                user = ct.WinDLL("user32", use_last_error=True)
                user.SetWindowPos.argtypes = (win.HWND, win.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, win.UINT)
                if not user.SetWindowPos(handle, 1, 0, 0, 0, 0, 0x0013):
                    print("No se pudo dejar la ventana grande detras de las demas.")
            return
        if len(windows) > 1:
            break
        time.sleep(0.1)
    print("No se pudo ubicar una ventana unica de " + names[0] + ".")


def open_chrome_profiles(urls, area):
    existing = app_windows("chrome.exe") if area else set()
    subprocess.Popen([str(chrome_path()), "--new-window", *urls])
    if area is None:
        return
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        added = app_windows("chrome.exe") - existing
        if len(added) == 1:
            time.sleep(0.25)
            if app_windows("chrome.exe") - existing == added:
                position_window(next(iter(added)), area)
                return
        if len(added) > 1:
            break
        time.sleep(0.1)
    print("No se pudo identificar la ventana nueva de perfiles.")


def open_spotify_playlist(playlist):
    playlist_id = re.fullmatch(SPOTIFY_URL, playlist)[1]
    os.startfile(f"spotify:playlist:{playlist_id}")
    from spotify_nexus import play_on_pc
    return play_on_pc(playlist_id)


def restore_workspace(live, browser_call=False):
    config = workspace_settings()
    started = time.monotonic()
    projects = Path.home() / ".claude" / "projects"
    displays = monitor_areas(primary_first=True)
    main_name, primary = next(iter(displays.items()), ("principal", None))
    secondary_name, secondary = next(iter(list(displays.items())[1:]), (main_name, None))

    def run(label, action):
        if not live:
            print(f"Simulacion: {label}")
            return
        phase = time.monotonic()
        try:
            result = action()
            print(f"{label}: {result if isinstance(result, str) else 'solicitado.'}", flush=True)
            return result
        except Exception as exc:
            print(f"{label}: {exc}", file=sys.stderr)
        finally:
            print(f"Tiempo {label}: {time.monotonic()-phase:.2f} s", flush=True)

    def rectangle(bounds, col, row, cols=2, rows=2):
        if bounds is None:
            return None
        x, y, width, height = bounds
        x0, x1 = col * width // cols, (col + 1) * width // cols
        y0, y1 = row * height // rows, (row + 1) * height // rows
        return x + x0, y + y0, x1 - x0, y1 - y0

    if secondary:
        claude_area, terminal_area = rectangle(primary, 0, 0, rows=1), rectangle(primary, 1, 0, rows=1)
        call, codex_area = rectangle(secondary, 0, 0), rectangle(secondary, 0, 1)
        profiles_area = rectangle(secondary, 1, 0, rows=1)
    else:
        claude_area, terminal_area = rectangle(primary, 0, 0), rectangle(primary, 1, 0)
        call, profiles_area = rectangle(primary, 0, 1), rectangle(primary, 1, 1)
        codex_area = None
    print(f"Principal ({main_name}): Claude Desktop izquierda, terminal derecha.")
    print(f"Segunda ({secondary_name}): llamada arriba izquierda, Codex abajo izquierda, Chrome toda la derecha." if secondary
          else "Un monitor: llamada abajo izquierda, perfiles Chrome abajo derecha.")

    def desktop_phase():
        if not app_windows("claude.exe", classes={"Chrome_WidgetWin_1"}):
            subprocess.Popen(["explorer.exe", r"shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"])
        ident, _, title = latest_claude(projects, "claude-desktop")
        if not title:
            raise RuntimeError("Falta un titulo verificable de Claude Desktop.")
        select_session(title, "Claude")
        arrange_claude_desktop(claude_area)
        return f"Claude Desktop {ident}: titulo visible verificado."

    def terminal_phase():
        ident, cwd, _ = latest_claude(projects, "cli")
        if not cwd.is_absolute() or not cwd.is_dir():
            raise RuntimeError(f"Falta la carpeta real de la sesion {ident}: {cwd}")
        print(f"Claude Code terminal: {ident} | {cwd}", flush=True)
        status = open_terminal((ident, cwd))
        arrange_claude_terminal(terminal_area, reused=status.startswith("ya abierta"))
        return status

    run("Volumen general de Windows al 50 %", set_volume)
    playlist = config.get("spotify_playlist")
    if playlist:
        run("Spotify primero", lambda: open_spotify_playlist(playlist))
    with ThreadPoolExecutor(max_workers=4) as workers:
        if playlist:
            workers.submit(run, "Ubicar Spotify", lambda: arrange_unique(
                secondary or primary, "spotify.exe", send_to_back=True))
        workers.submit(run, "Claude Desktop", desktop_phase)
        workers.submit(run, "Claude Code terminal", terminal_phase)
        chats = config.get("work_chats", [])
        if chats and all(url.startswith("https://chatgpt.com/local/") for url in chats):
            location = f"abajo izquierda ({secondary_name})" if codex_area else "sin mover su ventana"
            workers.submit(run, f"Ultimo hilo de Codex: {location}", lambda: restore_codex(codex_area))
        elif chats:
            run("Sesiones de trabajo en una ventana", lambda: subprocess.Popen([
                str(chrome_path()), "--new-window", *chats]))
        profiles = config.get("profiles", [])
        if profiles:
            run("GitHub y X juntos a la derecha", lambda: open_chrome_profiles(profiles, profiles_area))
        dot_url = config.get("dot_url", DOT_URL)
        if browser_call:
            key = config.get("browser_call_key", "")
            run(f"Llamada de tu Dot a la izquierda ({secondary_name})",
                lambda: request_dot_call(browser_action_url(dot_url, "call", key), call))
        else:
            run(f"Chat de tu Dot a la izquierda ({secondary_name})", lambda: open_browser_window(dot_url, call))
    print(f"Arranque del escritorio: {time.monotonic()-started:.2f} s", flush=True)


def request_dot_call(url, area):
    installed = ROOT / "maven-dot-extension"
    profiles = []
    for pref in (Path.home() / "AppData/Local/Google/Chrome/User Data").glob("*/Secure Preferences"):
        try:
            settings = json.loads(pref.read_bytes()).get("extensions", {}).get("settings", {})
            if any(not item.get("disable_reasons") and Path(item.get("path", "")).resolve() == installed.resolve()
                   for item in settings.values()):
                profiles.append(pref.parent.name)
        except (OSError, ValueError):
            continue
    if len(profiles) != 1:
        raise RuntimeError("No se identifico un perfil unico con la extension habilitada.")
    open_browser_window(url, area, profile=profiles[0], position_by_marker=True)
    print(f"Solicitud firmada enviada a Chrome ({profiles[0]}).", flush=True)
    nonce = url.rsplit(".", 2)[1]
    deadline = time.monotonic() + 24
    seen = set()
    while time.monotonic() < deadline:
        for stage in ("active", "clicked", "chat"):
            if stage in seen:
                continue
            windows = app_windows("chrome.exe", title=f"Maven-{nonce}-{stage}")
            if len(windows) == 1:
                if not seen and area is not None:
                    try:
                        position_window(next(iter(windows)), area)
                    except OSError:
                        print("Chat identificado; Windows no confirmo su ubicacion.", flush=True)
                seen.add(stage)
                if stage == "active":
                    return "Chat autorizado abierto; control para terminar llamada visible."
                print("Chat autorizado abierto" + ("; inicio pulsado." if stage == "clicked" else "."), flush=True)
        time.sleep(0.3)
    return ("Chat confirmado; llamada sin confirmar." if seen else
            "Sin acuse de la extension para este chat; llamada sin confirmar.")


def start_dot_call(live):
    config = workspace_settings()
    url = browser_action_url(config.get("dot_url", DOT_URL), "call",
                             config.get("browser_call_key", ""))
    if not live:
        print("Simulación: llamada con tu Dot en Chrome.")
        return
    area = monitor_area(config.get("laptop_display", "DISPLAY1"))
    try:
        print(request_dot_call(url, area), flush=True)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launch", action="store_true", help="aplicar el volumen y abrir las ventanas")
    parser.add_argument("--browser-call", action="store_true",
                        help="solicitar una llamada a la extensión privada de Chrome")
    parser.add_argument("--only-call", action="store_true",
                        help="probar la llamada con el Dot sin restaurar el escritorio")
    args = parser.parse_args()
    try:
        if args.only_call:
            start_dot_call(args.launch)
        else:
            restore_workspace(args.launch, args.browser_call)
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
