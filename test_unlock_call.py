"""One-shot Windows session notification test for the local Maven launcher."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_LOCK = 7
WTS_SESSION_UNLOCK = 8

def wait_for_unlock(seconds):
    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    wts = c.WinDLL("wtsapi32", use_last_error=True)
    proc_type = c.WINFUNCTYPE(c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

    def api(dll, name, result, *args):
        fn = getattr(dll, name)
        fn.restype, fn.argtypes = result, args
        return fn

    default = api(user, "DefWindowProcW", c.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    instance = api(kernel, "GetModuleHandleW", w.HMODULE, w.LPCWSTR)(None)
    create = api(user, "CreateWindowExW", w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR,
                 w.DWORD, c.c_int, c.c_int, c.c_int, c.c_int, w.HWND, w.HMENU,
                 w.HINSTANCE, w.LPVOID)
    destroy = api(user, "DestroyWindow", w.BOOL, w.HWND)
    peek = api(user, "PeekMessageW", w.BOOL, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT)
    dispatch = api(user, "DispatchMessageW", c.c_ssize_t, c.POINTER(w.MSG))
    register = api(wts, "WTSRegisterSessionNotification", w.BOOL, w.HWND, w.DWORD)
    unregister = api(wts, "WTSUnRegisterSessionNotification", w.BOOL, w.HWND)

    class WindowClass(c.Structure):
        _fields_ = [
            ("style", w.UINT), ("wnd_proc", proc_type), ("class_extra", c.c_int),
            ("window_extra", c.c_int), ("instance", w.HINSTANCE), ("icon", w.HANDLE),
            ("cursor", w.HANDLE), ("brush", w.HANDLE), ("menu_name", w.LPCWSTR),
            ("class_name", w.LPCWSTR),
        ]

    unlocked = False

    @proc_type
    def on_event(hwnd, msg, reason, session_id):
        nonlocal unlocked
        if msg == WM_WTSSESSION_CHANGE:
            if reason == WTS_SESSION_LOCK:
                print("Bloqueo detectado.", flush=True)
            elif reason == WTS_SESSION_UNLOCK:
                unlocked = True
            return 0
        return default(hwnd, msg, reason, session_id)

    name = "MavenUnlockTest" + uuid4().hex
    wc = WindowClass()
    wc.wnd_proc, wc.instance, wc.class_name = on_event, instance, name
    register_class = api(user, "RegisterClassW", w.ATOM, c.POINTER(WindowClass))
    unregister_class = api(user, "UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)
    if not register_class(c.byref(wc)):
        raise c.WinError(c.get_last_error())
    hwnd = None
    registered = False
    try:
        hwnd = create(0, name, "Maven unlock test", 0, 0, 0, 0, 0,
                      None, None, instance, None)
        if not hwnd:
            raise c.WinError(c.get_last_error())
        registered = bool(register(hwnd, 0))  # NOTIFY_FOR_THIS_SESSION
        if not registered:
            raise c.WinError(c.get_last_error())
        print(f"Esperando un desbloqueo de Windows ({seconds:g} s). Ctrl+C para cancelar.", flush=True)
        deadline = time.monotonic() + seconds
        msg = w.MSG()
        while time.monotonic() < deadline:
            while peek(c.byref(msg), hwnd, 0, 0, 1):
                dispatch(c.byref(msg))
                if unlocked:
                    return True
            time.sleep(0.08)
        return False
    finally:
        if registered:
            unregister(hwnd)
        if hwnd:
            destroy(hwnd)
        unregister_class(name, instance)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--launch", action="store_true", help="Solicita una llamada al desbloquear.")
    parser.add_argument("--workspace", action="store_true",
                        help="Restaura el escritorio completo en vez de solo la llamada.")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args()
    if not 0 < args.timeout <= 600:
        parser.error("--timeout debe estar entre 0 y 600 segundos")
    if sys.platform != "win32":
        parser.error("esta prueba requiere Windows")
    try:
        if not wait_for_unlock(args.timeout):
            print("No llego ningun evento de desbloqueo. No se inicio la llamada.")
            return 0
        print("Desbloqueo detectado.", flush=True)
        if not args.launch:
            return 0
        script = Path(__file__).with_name("restore_workspace.py")
        mode = "--browser-call" if args.workspace else "--only-call"
        return subprocess.run([sys.executable, "-B", str(script), "--launch", mode]).returncode
    except KeyboardInterrupt:
        print("Prueba cancelada.")
        return 0
    except OSError as error:
        print(f"No se pudo registrar o ejecutar la prueba: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
