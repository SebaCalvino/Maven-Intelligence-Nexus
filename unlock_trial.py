"""One interactive, bounded voice activation after a Windows session unlock."""
import ctypes as ct
from ctypes import wintypes as win
from datetime import datetime
from pathlib import Path
import sys
import time

def desktop_ready():
    user = ct.WinDLL("user32", use_last_error=True)
    user.OpenInputDesktop.argtypes = [win.DWORD, win.BOOL, win.DWORD]
    user.OpenInputDesktop.restype = win.HANDLE
    user.GetUserObjectInformationW.argtypes = [
        win.HANDLE, ct.c_int, ct.c_void_p, win.DWORD, ct.POINTER(win.DWORD)]
    user.CloseDesktop.argtypes = [win.HANDLE]
    h = user.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    if not h:
        return False
    name = ct.create_unicode_buffer(128)
    needed = win.DWORD()
    try:
        return bool(user.GetUserObjectInformationW(
            h, 2, name, ct.sizeof(name), ct.byref(needed))) and name.value == "Default"
    finally:
        user.CloseDesktop(h)

def find_microphone(sd):
    candidates = [index for index, dev in enumerate(sd.query_devices())
                  if dev["max_input_channels"] > 0
                  and "intel" in dev["name"].casefold()
                  and "microphone array" in dev["name"].casefold()
                  and sd.query_hostapis(dev["hostapi"])["name"] == "Windows WASAPI"]
    if len(candidates) != 1:
        raise RuntimeError(f"Se esperaba una entrada Intel WASAPI; encontradas: {len(candidates)}.")
    return candidates[0]

def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    import os
    from contextlib import redirect_stdout, redirect_stderr
    path = Path(os.environ["LOCALAPPDATA"]) / "MavenIntelligenceNexus"
    path.mkdir(exist_ok=True)
    with (path / "unlock-trial.log").open("w", encoding="utf-8", buffering=1) as log:
        with redirect_stdout(log), redirect_stderr(log):
            try:
                print(datetime.now().isoformat(timespec="seconds"), "inicio de activacion")
                limit = time.monotonic() + 12
                while not desktop_ready():
                    if time.monotonic() >= limit:
                        print("Escritorio no disponible; no se activa el microfono.")
                        return 1
                    time.sleep(.25)
                import launcher
                import sounddevice as sd
                while True:
                    try:
                        device = find_microphone(sd)
                        break
                    except RuntimeError:
                        if time.monotonic() >= limit or not desktop_ready():
                            raise
                        time.sleep(.5)
                print(f"Microfono Intel WASAPI localizado: entrada {device}.")
                sys.argv = ["launcher", "listen", "--workspace", "--unlock-trial",
                            "--device", str(device)]
                if not args.dry_run:
                    sys.argv.append("--launch")
                launcher.main()
                return 0
            except Exception as error:
                print(type(error).__name__, str(error))
                return 1

if __name__ == "__main__":
    sys.exit(main())
