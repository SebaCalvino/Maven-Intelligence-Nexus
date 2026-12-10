"""Control local Spotify playback with explicit one-time PKCE consent."""
import argparse
import base64
import ctypes as c
from ctypes import wintypes as w
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen
import webbrowser

HOST, PORT, CALLBACK = "127.0.0.1", 8765, "/callback"
REDIRECT = f"http://{HOST}:{PORT}{CALLBACK}"
ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1/me/player"
SCOPES = "user-read-playback-state user-modify-playback-state"


def token_path():
    return Path(os.environ["LOCALAPPDATA"]) / "MavenIntelligenceNexus" / "spotify.dpapi"


def windows_encrypt(data, *, decrypt=False):
    class Blob(c.Structure):
        _fields_ = [("size", w.DWORD), ("data", c.POINTER(c.c_ubyte))]
    crypt = c.WinDLL("crypt32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    buf = (c.c_ubyte * len(data)).from_buffer_copy(data)
    source, target = Blob(len(data), buf), Blob()
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [c.POINTER(Blob), c.c_void_p, c.c_void_p, c.c_void_p,
                   c.c_void_p, w.DWORD, c.POINTER(Blob)]
    fn.restype = w.BOOL
    kernel.LocalFree.argtypes = [w.HLOCAL]
    kernel.LocalFree.restype = w.HLOCAL
    if not fn(c.byref(source), None, None, None, None, 1, c.byref(target)):
        raise c.WinError(c.get_last_error())
    try:
        return c.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(c.cast(target.data, w.HLOCAL))


def save_auth(data):
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = windows_encrypt(json.dumps(data).encode())
    pending = path.with_name(path.name + "." + secrets.token_hex(6))
    with pending.open("xb") as stream:
        stream.write(encoded)
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def request_json(method, url, *, bearer=None, form=None, payload=None, timeout=6):
    headers = {}
    body = None
    if bearer:
        headers["Authorization"] = "Bearer " + bearer
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form).encode("ascii")
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    with urlopen(Request(url, data=body, headers=headers, method=method), timeout=timeout) as response:
        raw = response.read(1 << 20)
        return json.loads(raw) if raw else {}


def authorize(client_id, device_name):
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    outcome = {}

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(3)
        def log_message(self, *_):
            pass
        def do_GET(self):
            query = urlsplit(self.path)
            values = parse_qs(query.query)
            if (query.path != CALLBACK or self.headers.get("Host") != f"{HOST}:{PORT}"
                or not secrets.compare_digest(values.get("state", [""])[0], state)):
                self.send_error(400, "Solicitud local no valida")
                return
            if values.get("code"):
                outcome["code"] = values["code"][0]
                content = b"Spotify envio el permiso. Volve a PowerShell para confirmar."
            else:
                outcome["denied"] = True
                content = b"Permiso no concedido. Podes cerrar esta ventana."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)

    args = dict(client_id=client_id, response_type="code", redirect_uri=REDIRECT,
                state=state, code_challenge_method="S256", code_challenge=challenge,
                scope=SCOPES)
    with HTTPServer((HOST, PORT), Callback) as server:
        server.timeout = 1
        print("Acepta el permiso en Spotify. Esperando hasta dos minutos.", flush=True)
        if not webbrowser.open(ACCOUNTS + "/authorize?" + urlencode(args)):
            raise RuntimeError("No se pudo abrir la autorizacion de Spotify.")
        deadline = time.monotonic() + 120
        while not outcome and time.monotonic() < deadline:
            server.handle_request()
    if not outcome.get("code"):
        raise RuntimeError("No se recibio el permiso de Spotify.")
    token = request_json("POST", ACCOUNTS + "/api/token",
                         form=dict(grant_type="authorization_code",
                                   code=outcome["code"], redirect_uri=REDIRECT,
                                   client_id=client_id, code_verifier=verifier))
    save_auth(dict(client_id=client_id, device_name=device_name,
                   refresh_token=token["refresh_token"]))
    print("Spotify vinculado.", flush=True)


def find_device(devices, target):
    if not target:
        return None
    matches = [d["id"] for d in devices
               if d.get("id") and not d.get("is_restricted")
               and d.get("type", "").casefold() == "computer"
               and d.get("name", "").strip().casefold() == target.strip().casefold()]
    return matches[0] if len(matches) == 1 else None


def play_on_pc(playlist_id):
    if not re.fullmatch(r"[a-zA-Z0-9]+", playlist_id):
        raise ValueError("Playlist de Spotify no valida.")
    deadline = time.monotonic() + 10

    def request(method, url, **kwargs):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        return request_json(method, url, timeout=min(remaining, 3), **kwargs)

    try:
        auth = json.loads(windows_encrypt(token_path().read_bytes(), decrypt=True))
        client, refresh, target = (auth[k] for k in ("client_id", "refresh_token", "device_name"))
        token = request("POST", ACCOUNTS + "/api/token",
                        form=dict(grant_type="refresh_token", refresh_token=refresh, client_id=client))
        bearer = token["access_token"]
        if token.get("refresh_token") and token["refresh_token"] != refresh:
            save_auth(dict(client_id=client, device_name=target, refresh_token=token["refresh_token"]))
        device = None
        while time.monotonic() < deadline:
            device = find_device(request("GET", API + "/devices", bearer=bearer).get("devices", []), target)
            if device:
                break
            time.sleep(0.2)
        if not device:
            return "No se encontro el reproductor unico de la notebook dentro del plazo."
        context = f"spotify:playlist:{playlist_id}"
        request("PUT", API + "/play?" + urlencode(dict(device_id=device)), bearer=bearer,
                payload=dict(context_uri=context))
        volume = "volumen al 70 % solicitado"
        try:
            request("PUT", API + "/volume?" + urlencode(dict(device_id=device, volume_percent=70)), bearer=bearer)
        except (OSError, ValueError):
            volume = "volumen al 70 % sin confirmar"
        while time.monotonic() < deadline:
            state = request("GET", API, bearer=bearer)
            if (state.get("is_playing") is True and (state.get("device") or {}).get("id") == device
                    and (state.get("context") or {}).get("uri") == context):
                return f"Playlist reproduciendose en la notebook, {volume}."
            time.sleep(0.2)
        return "Plazo agotado sin confirmar la playlist en reproduccion en la notebook."
    except TimeoutError:
        return "Tiempo agotado antes de confirmar reproduccion local; continua el escritorio."
    except HTTPError as error:
        return f"Spotify no confirmo reproduccion (HTTP {error.code})."
    except (OSError, URLError, ValueError, KeyError, TypeError):
        return "No se pudo usar la vinculacion local de Spotify."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize", action="store_true", help="Vincula tu cuenta desde Spotify.")
    parser.add_argument("--device", default=os.environ.get("COMPUTERNAME", ""),
                        help="Nombre exacto que Spotify muestra para esta PC.")
    args = parser.parse_args()
    if not args.authorize:
        parser.print_help()
        return 0
    client_id = input("Client ID de la app Spotify (no el Secret): ").strip()
    if not re.fullmatch(r"[a-fA-F0-9]{32}", client_id) or not args.device.strip():
        parser.error("Client ID invalido o falta el nombre de esta PC.")
    try:
        authorize(client_id, args.device.strip())
        return 0
    except HTTPError as error:
        print(f"No se pudo vincular Spotify (HTTP {error.code}).", file=sys.stderr)
        return 1
    except (RuntimeError, OSError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
