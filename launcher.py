"""Lanzador local de Maven Intelligence Nexus para Windows y macOS."""
import argparse
from array import array
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import unicodedata
from workspace_common import https_destination_host

ROOT = Path(__file__).resolve().parent
WHISPER_RATE = 16000
PROJECT_NAME = "Maven Intelligence Nexus"


def normalize(value):
    words = unicodedata.normalize("NFC", value.casefold())
    phrase = " ".join(re.findall(r"\w+", words))
    # Variantes de escritura de las frases predeterminadas que conserva Whisper.
    return {
        "maven bolví": "maven volví",
        "maven bolvi": "maven volví",
        "maven volvi": "maven volví",
        "maven enciendete": "maven enciéndete",
        "maven estoy de cuenta": "maven estoy de vuelta",
        "abri maven": "abrí maven",
    }.get(phrase, phrase)


class Gate:
    def __init__(self, profile):
        self.first = self.deadline = None
        self.ready = -math.inf
        self.minimum, self.maximum, self.window, self.cooldown = [
            profile[k] for k in ("min_gap", "max_gap", "window", "cooldown")
        ]
        self.phrases = {normalize(s) for s in [*profile["phrases"],
                                               *profile.get("phrase_aliases", [])]}
        default_hotword = "Maven" if any("maven" in s.split() for s in self.phrases) else None
        configured_hotword = profile.get("hotword", default_hotword)
        self.hotword = configured_hotword.strip() or None if isinstance(configured_hotword, str) else None
        self.language = profile.get("language", "es")

    def clap(self, now):
        if now < self.ready or self.listening(now):
            return False
        if self.first is None or now - self.first > self.maximum:
            self.first = now
        elif now - self.first >= self.minimum:
            self.first = None
            self.deadline = now + self.window
            return True
        return False

    def listening(self, now):
        if self.deadline is not None and now >= self.deadline:
            self.deadline = None
        return self.deadline is not None

    def phrase(self, value, now):
        if self.listening(now) and normalize(value) in self.phrases:
            self.ready = now + self.cooldown
            self.deadline = None
            return True
        return False


class Pulse:
    """Cuenta un transitorio al terminar, tras medir su duración en bloques de 10 ms."""
    def __init__(self, threshold):
        self.threshold = threshold
        self.length = self.quiet = 0
        self.sharp = self.armed = False

    def feed(self, samples):
        self.reason = ""
        peak = max(map(abs, samples))
        if peak >= self.threshold:
            if self.length == 0:
                self.armed = self.quiet >= 5
            self.quiet = 0
            self.length += 1
            rms = math.sqrt(sum(x*x for x in samples) / len(samples))
            self.sharp |= peak >= 1.8 * rms
            return False
        self.quiet += 1
        hit = self.armed and self.sharp and 1 <= self.length <= 8
        if self.length and not hit:
            if not self.armed:
                self.reason = "sin pausa previa"
            elif self.length > 8:
                self.reason = "sonido sostenido"
            else:
                self.reason = "sin ataque marcado"
        self.length = 0
        self.sharp = self.armed = False
        return hit


def targets(profile):
    result = []
    for dest in profile["destinations"]:
        if dest == "":
            continue
        if dest == "claude":
            result.append(("Claude Desktop", "claude://"))
        elif re.fullmatch(r"https://chatgpt\.com/c/[A-Za-z0-9-]+", dest):
            result.append(("ChatGPT", dest))
        elif re.fullmatch(r"https://open\.spotify\.com/(track|playlist)/[A-Za-z0-9]+", dest):
            result.append(("Spotify", dest))
        else:
            result.append((https_destination_host(dest), dest))
    return result


def model_location(profile):
    model = profile.get("model")
    if not isinstance(model, str) or not model.strip() or any(ord(char) < 32 for char in model):
        raise ValueError("model debe ser una carpeta local no vacía.")
    path = Path(model).expanduser()
    return path if path.is_absolute() else ROOT / path


def dispatch(items, live):
    for name, uri in items:
        if not live:
            print("Simulación:", name)
        elif sys.platform == "darwin":
            from desktop_macos import Action, destination_argv, run_action
            run_action(Action(name, destination_argv(uri)))
        else:
            try:
                os.startfile(uri)
            except OSError:
                print("Windows no pudo abrir", name, file=sys.stderr)


def restore_confirmed_workspace(live):
    if sys.platform == "darwin":
        from desktop_macos import restore_workspace
    else:
        from restore_workspace import restore_workspace
    restore_workspace(live)


def devices(sd):
    default = sd.default.device[0]
    for index, info in enumerate(sd.query_devices()):
        if info["max_input_channels"]:
            host = sd.query_hostapis(info["hostapi"])["name"]
            mark = " (predeterminada)" if index == default else ""
            print(f'{index}: {info["name"]} [{host}]{mark}')


def resolve_input_device(sd, selector):
    if selector is None:
        return None
    if isinstance(selector, int) and not isinstance(selector, bool) and selector >= 0:
        return selector
    if not isinstance(selector, str) or not selector.strip():
        raise ValueError("--device requiere un índice o nombre de entrada.")
    term = selector.strip()
    if term.isdecimal():
        return int(term)
    if term.startswith("-") and term[1:].isdecimal():
        raise ValueError("--device requiere un índice positivo o cero.")
    inputs = [(index, info["name"]) for index, info in enumerate(sd.query_devices())
              if info["max_input_channels"] > 0]
    exact = [index for index, name in inputs if name.casefold() == term.casefold()]
    matches = exact or [index for index, name in inputs if term.casefold() in name.casefold()]
    if len(matches) != 1:
        reason = "no existe" if not matches else "coincide con varias entradas"
        raise ValueError(f"--device {reason}; usá un índice de launcher.py devices.")
    return matches[0]


def capture_format(sd, device):
    info = sd.query_devices(device, "input")
    index = info["index"]
    rate = round(info["default_samplerate"])
    failures = []
    for channels in range(1, info["max_input_channels"] + 1):
        settings = dict(device=index, samplerate=rate, channels=channels, dtype="int16")
        try:
            sd.check_input_settings(**settings)
        except sd.PortAudioError as exc:
            failures.append(f"{channels} canal(es): {exc}")
        else:
            return info, settings
    details = " | ".join(failures)
    raise ValueError(f'Entrada {index} ({info["name"]}) sin formato int16 compatible a {rate} Hz. {details}')


def open_input(sd, settings, blocksize):
    try:
        return sd.RawInputStream(**settings, blocksize=blocksize)
    except sd.PortAudioError as exc:
        raise RuntimeError(
            f'No se pudo abrir la entrada {settings["device"]} a {settings["samplerate"]} Hz '
            f'con {settings["channels"]} canal(es): {exc}'
        ) from exc


def pulse_samples(data, channels):
    samples = array("h", bytes(data))
    if channels == 1:
        return samples
    # Evalúa el canal con mayor pico sin atenuar el aplauso al combinar canales.
    return max((samples[offset::channels] for offset in range(channels)),
               key=lambda channel: max(map(abs, channel)))


def whisper_samples(audio, rate, channels, *, select_channel=False):
    import av
    import numpy as np

    samples = np.frombuffer(audio, dtype=np.int16).reshape(-1, channels)
    if select_channel:
        levels = samples.std(axis=0, dtype=np.float32)
        channel = int(levels.argmax())
        mono = samples[:, channel].astype(np.float32) / 32768
        print(f"RMS por canal (sin continua): {levels.round().astype(int).tolist()} | canal {channel+1}", flush=True)
    else:
        mono = samples.mean(axis=1, dtype=np.float32) / 32768
    if rate == WHISPER_RATE:
        return mono
    frame = av.AudioFrame.from_ndarray(mono.reshape(1, -1), format="flt", layout="mono")
    frame.sample_rate = rate
    resampler = av.AudioResampler(format="flt", layout="mono", rate=WHISPER_RATE)
    converted = resampler.resample(frame) + resampler.resample(None)
    if not converted:
        return np.empty(0, dtype=np.float32)
    return np.concatenate([part.to_ndarray()[0] for part in converted])


def suggested_threshold(background, claps):
    # Dos golpes separados deben sobresalir del ambiente.
    floor = sorted(background)[int(.95 * (len(background) - 1))]
    peaks = sorted(claps, reverse=True)
    if len(peaks) < 2 or peaks[1] < max(100, floor * 3):
        return None
    return max(50, int((floor + peaks[1]) / 2))


def calibrate(stream, rate, blocksize, check_session=None):
    print("Calibración: guardá silencio durante 2 segundos.", flush=True)
    def peak():
        data, overflow = stream.read(blocksize)
        if check_session:
            check_session()
        if overflow:
            raise RuntimeError("Audio interrumpido durante la calibración.")
        return max(map(abs, array("h", bytes(data))))
    background = [peak() for _ in range(round(2 * rate / blocksize))]
    peaks = []
    for number in (1, 2, 3):
        print(f"Aplaudí una vez ahora ({number}/3).", flush=True)
        peaks.append(max(peak() for _ in range(round(1.5 * rate / blocksize))))
    value = suggested_threshold(background, peaks)
    print(f"Calibración: ambiente_max={max(background)} picos={peaks} umbral={value}")
    if value is None:
        raise ValueError("Señal insuficiente. Revisá la entrada con diagnose sin --calibrate.")
    return value


def diagnose(stream, profile, gate, rate, blocksize, channels, check_session=None):
    detector = Pulse(profile["threshold"])
    count = peak = energy = frames = 0
    report_blocks = round(0.5 * rate / blocksize)
    while True:
        data, overflow = stream.read(blocksize)
        if check_session:
            check_session()
        if overflow:
            raise RuntimeError("Se perdieron muestras. Reiniciá la prueba.")
        samples = pulse_samples(data, channels)
        peak = max(peak, max(map(abs, samples)))
        energy += sum(x*x for x in samples)
        frames += 1
        count += 1
        now = count * blocksize / rate
        if detector.feed(samples):
            first = gate.first
            if gate.clap(now):
                print(f"Par aceptado: intervalo={now-first:.2f} s", flush=True)
                gate.deadline = None
            elif first is None:
                print("Primer aplauso", flush=True)
            elif gate.first == now:
                print(f"Intervalo largo ({now-first:.2f} s); nuevo primer aplauso", flush=True)
            else:
                print(f"Intervalo corto ({now-first:.2f} s)", flush=True)
        elif detector.reason:
            print("Pulso rechazado:", detector.reason, flush=True)
        if frames == report_blocks:
            state = "silencio digital" if peak == 0 else (
                "bajo el umbral" if peak < detector.threshold else "superó el umbral")
            print(f"Nivel: pico={peak} RMS={math.sqrt(energy/(blocksize*frames)):.0f} "
                  f"umbral={detector.threshold} {state}", flush=True)
            frames = peak = energy = 0


def confirm_voice(model, samples, gate, captured_at, debug_voice):
    if not samples.size:
        print("La ventana terminó sin audio para transcribir.", flush=True)
        return False
    segments, _ = model.transcribe(
        samples, language=gate.language, vad_filter=True, condition_on_previous_text=False,
        vad_parameters={"min_silence_duration_ms": 250}, hotwords=gate.hotword,
    )
    value = " ".join(part.text for part in segments).strip()
    if debug_voice:
        peak = round(float(abs(samples).max()) * 32768)
        rms = round(math.sqrt(float((samples * samples).mean())) * 32768)
        print(f"Audio de voz: pico={peak} RMS={rms} | {samples.size / WHISPER_RATE:.2f} s",
              flush=True)
        print(f"Whisper oyó: {value!r}" if value else "Whisper oyó: (sin texto)", flush=True)
    if not normalize(value):
        print("La ventana terminó sin voz reconocida.", flush=True)
    elif gate.phrase(value, captured_at):
        print("Frase confirmada.", flush=True)
        return True
    else:
        print("La frase reconocida no confirmó la activación.", flush=True)
    return False


def voice_cue():
    import winsound
    try:
        winsound.Beep(850, 135)
    except (RuntimeError, OSError):
        pass


def listen_after_unlock(sd, settings, blocksize, load_model, phrases, deadline):
    from collections import deque
    from concurrent.futures import ThreadPoolExecutor
    from unlock_trial import desktop_ready

    rate = settings["samplerate"]
    channels = settings["channels"]
    # Ventanas superpuestas para reconocer frases que cruzan un corte.
    recent = deque(maxlen=round(3 * rate / blocksize))
    stride = round(1.5 * rate / blocksize)
    started = time.monotonic()
    print("Cargando modelo local.", flush=True)
    model = load_model()
    print(f"Modelo listo en {time.monotonic()-started:.2f} s.", flush=True)

    def recognized(data):
        decoding = time.monotonic()
        samples = whisper_samples(data, rate, channels, select_channel=True)
        for language in ("es", "en"):
            segments, _ = model.transcribe(samples, language=language, vad_filter=True,
                                           condition_on_previous_text=False, hotwords="Maven Nexus")
            value = normalize(" ".join(segment.text for segment in segments))
            if value in {"meiven nexus", "maiven nexus"}:
                value = "maven nexus"
            matched = value != "maven" and value in phrases
            # Only retry short, unrecognized speech for the bilingual commands.
            if matched or not value or value == "maven" or len(value.split()) > 3:
                break
        state = "frase aceptada" if matched else ("voz sin coincidencia" if value else "sin texto")
        print(f"Reconocimiento: {state} | {time.monotonic()-decoding:.2f} s", flush=True)
        return matched

    def active():
        return time.monotonic() < deadline and desktop_ready()

    if not active():
        print("Escucha cancelada antes de abrir la entrada.", flush=True)
        return False
    with ThreadPoolExecutor(max_workers=1) as worker:
        with open_input(sd, settings, blocksize) as stream:
            from threading import Thread
            signaled = False
            overflows = 0
            pending = None
            count = 0
            while active():
                data, overflow = stream.read(blocksize)
                if not signaled and not overflow and data and active():
                    print(f"Primer bloque recibido a {time.monotonic()-started:.2f} s; listo para hablar.", flush=True)
                    Thread(target=voice_cue, daemon=True).start()
                    signaled = True
                if overflow:
                    overflows += 1
                    if overflows == 1:
                        print("Desborde de entrada; se reinicia la ventana.", flush=True)
                    recent.clear()
                    count = 0
                recent.append(bytes(data))
                count += 1
                if pending is not None and pending.done():
                    if pending.result():
                        return active()
                    pending = None
                if count >= stride and pending is None:
                    pending = worker.submit(recognized, b"".join(recent))
                    count = 0
    reason = "plazo agotado" if time.monotonic() >= deadline else "escritorio bloqueado"
    print(f"Fin de escucha: {reason}, desbordes={overflows}, {time.monotonic()-started:.2f} s", flush=True)
    return False


def listen(profile, gate, items, live, device, diagnostic, calibration, debug_voice=False,
           workspace=False, unlock_trial=False):
    import sounddevice as sd

    check_session = None
    if sys.platform == "darwin":
        from desktop_macos import require_unlocked
        check_session = require_unlocked
        check_session()

    info, settings = capture_format(sd, resolve_input_device(sd, device))
    index = settings["device"]
    rate = settings["samplerate"]
    channels = settings["channels"]
    blocksize = round(rate / 100)
    host = sd.query_hostapis(info["hostapi"])["name"]
    print(f'Entrada: {index} {info["name"]} [{host}] | {channels} canal(es), {rate} Hz', flush=True)
    if diagnostic or calibration:
        if check_session:
            check_session()
        with open_input(sd, settings, blocksize) as stream:
            if calibration:
                profile["threshold"] = calibrate(stream, rate, blocksize, check_session)
                if not diagnostic:
                    print(f"Umbral sugerido para listen: --threshold {profile['threshold']}")
            if diagnostic:
                print(f"Intervalo válido: {gate.minimum} a {gate.maximum} s. Ctrl+C para salir.")
                diagnose(stream, profile, gate, rate, blocksize, channels, check_session)
                return

    if unlock_trial:
        from unlock_trial import desktop_ready
        if not desktop_ready():
            return
    model_path = model_location(profile)
    if not model_path.is_dir():
        raise ValueError("Falta el modelo multilingüe local. Consultá README.md.")
    def load_voice_model():
        from faster_whisper import WhisperModel
        return WhisperModel(str(model_path), device="cpu", compute_type="int8", local_files_only=True)

    if unlock_trial:
        deadline = time.monotonic() + 60
        if listen_after_unlock(sd, settings, blocksize, load_voice_model, gate.phrases, deadline):
            from restore_workspace import restore_workspace
            if desktop_ready() and time.monotonic() < deadline:
                print(f"Deteccion de voz (carga y espera incluidas): {time.monotonic()-(deadline-60):.2f} s", flush=True)
                restore_workspace(live, browser_call=True)
        return

    model = load_voice_model()
    print("Escuchando aplausos. Ctrl+C para salir.", flush=True)
    while True:
        detector = Pulse(profile["threshold"])
        audio = bytearray()
        if check_session:
            check_session()
        with open_input(sd, settings, blocksize) as stream:
            start = time.monotonic()
            frames = 0
            while True:
                frame, overflow = stream.read(blocksize)
                if check_session:
                    check_session()
                frames += 1
                now = start + frames * blocksize / rate
                if overflow:
                    raise RuntimeError("Audio interrumpido. Reiniciá el lanzador.")
                if gate.deadline is not None:
                    if now >= gate.deadline:
                        break
                    audio.extend(frame)
                    captured_at = now
                else:
                    samples = pulse_samples(frame, channels)
                    if detector.feed(samples):
                        if gate.clap(now):
                            print("Decí la frase.", flush=True)
        if check_session:
            check_session()
        if audio:
            samples = whisper_samples(audio, rate, channels)
            audio.clear()
            if confirm_voice(model, samples, gate, captured_at, debug_voice):
                gate.ready = time.monotonic() + gate.cooldown
                if workspace:
                    restore_confirmed_workspace(live)
                else:
                    dispatch(items, live)
        else:
            print("La ventana terminó sin audio para transcribir.", flush=True)
        gate.deadline = None
        print("Esperando aplausos.", flush=True)


def validate_profile(profile):
    if not isinstance(profile, dict):
        raise ValueError("El perfil debe ser un objeto JSON.")
    try:
        times = [profile[key] for key in ("min_gap", "max_gap", "window", "cooldown")]
        phrases = profile["phrases"]
        destinations = profile["destinations"]
        threshold = profile["threshold"]
    except KeyError as exc:
        raise ValueError(f"Falta {exc.args[0]} en el perfil.") from exc
    if not all(type(value) in (int, float) and math.isfinite(value) and value > 0 for value in times) or times[0] >= times[1]:
        raise ValueError("Revisá los tiempos positivos y el intervalo entre aplausos.")
    if not isinstance(phrases, list) or not phrases or not all(
        isinstance(phrase, str) and normalize(phrase) for phrase in phrases
    ):
        raise ValueError("Configurá una lista con al menos una frase válida.")
    aliases = profile.get("phrase_aliases", [])
    if not isinstance(aliases, list) or len(aliases) > 32 or any(
        not isinstance(alias, str) or not normalize(alias) or len(alias) > 120
        for alias in aliases
    ):
        raise ValueError("phrase_aliases debe ser una lista de hasta 32 frases válidas.")
    normalized_phrases = [normalize(value) for value in [*phrases, *aliases]]
    if len(normalized_phrases) != len(set(normalized_phrases)):
        raise ValueError("Las frases y variantes deben ser distintas tras normalizarse.")
    if not isinstance(destinations, list) or any(not isinstance(item, str) for item in destinations):
        raise ValueError("Destinations debe ser una lista de enlaces o nombres válidos.")
    hotword = profile.get("hotword")
    if hotword is not None and (not isinstance(hotword, str) or len(hotword) > 64 or any(ord(char) < 32 for char in hotword)):
        raise ValueError("Hotword debe ser texto de hasta 64 caracteres o null.")
    language = profile.get("language", "es")
    if language is not None and (not isinstance(language, str) or not re.fullmatch(r"[a-z]{2,3}", language)):
        raise ValueError("language debe ser un código de idioma de Whisper o null.")
    if type(threshold) is not int or not 0 < threshold < 32768:
        raise ValueError("Umbral fuera de rango.")
    model_location(profile)
    return times


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["demo", "manual", "listen", "devices", "diagnose", "doctor"])
    parser.add_argument("--launch", action="store_true", help="abrir destinos al confirmar")
    parser.add_argument("--profile", type=Path, default=ROOT / "profile.local.json")
    parser.add_argument("--device", help="índice o nombre único de entrada de devices")
    parser.add_argument("--threshold", type=int, help="umbral temporal")
    parser.add_argument("--calibrate", action="store_true", help="medir ambiente y tres aplausos")
    parser.add_argument("--debug-voice", action="store_true",
                        help="mostrar niveles y transcripción local en listen en seco")
    parser.add_argument("--workspace", action="store_true",
                        help="restaurar el espacio de trabajo al confirmar la frase")
    parser.add_argument("--unlock-trial", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.unlock_trial and sys.platform != "win32":
        parser.error("--unlock-trial solo está disponible en Windows")
    if args.unlock_trial and (args.mode != "listen" or not args.workspace or args.calibrate):
        parser.error("--unlock-trial requiere listen --workspace, sin calibracion")
    if args.workspace and args.mode not in ("listen", "demo"):
        parser.error("--workspace requiere listen o demo")
    if args.debug_voice and (args.mode != "listen" or args.launch):
        parser.error("--debug-voice requiere listen en seco")
    if args.mode == "devices":
        import sounddevice as sd
        devices(sd)
        return
    if args.mode == "diagnose" and args.launch:
        parser.error("diagnose solo mide niveles")
    path = args.profile
    if path == ROOT / "profile.local.json" and not path.exists():
        path = ROOT / "profile.example.json"
    profile = json.loads(path.read_text(encoding="utf-8-sig"))
    if args.threshold is not None:
        if not isinstance(profile, dict):
            raise ValueError("El perfil debe ser un objeto JSON.")
        profile["threshold"] = args.threshold
    times = validate_profile(profile)
    if args.unlock_trial:
        profile["phrases"] = [*profile["phrases"], "abrí Maven", "Maven, volví",
                             "Maven, wake up", "Wake up, Maven", "Maven Nexus"]
    gate = Gate(profile)
    items = targets(profile)
    if args.mode == "doctor":
        from workspace_common import split_work_chats, workspace_settings

        config = workspace_settings()
        local, web = split_work_chats(config.get("work_chats", []))
        print(f"Perfil válido: {len(items)} destinos; {len(profile['phrases'])} frases; "
              f"{len(profile.get('phrase_aliases', []))} variantes.")
        model_path = model_location(profile)
        print(f"Modelo local: {'disponible' if model_path.is_dir() else 'no encontrado'} ({model_path}).")
        print(f"Workspace válido: {len(local)} chats locales, {len(web)} chats web, "
              f"{len(config.get('profiles', []))} perfiles.")
        if sys.platform == "win32":
            from restore_workspace import browser_path

            browser = config.get("windows_web_browser", "chrome")
            try:
                print(f"Navegador web encontrado: {browser_path(browser)}")
            except FileNotFoundError as exc:
                print(f"Navegador web: {exc}")
            if browser == "edge" and (config.get("open_dot", True) or config.get("profiles")):
                try:
                    print(f"Chrome para Dot/perfiles: {browser_path('chrome')}")
                except FileNotFoundError as exc:
                    print(f"Chrome para Dot/perfiles: {exc}")
        print("Diagnóstico terminado sin abrir aplicaciones ni micrófono.")
        return
    if args.mode == "demo":
        gate.clap(0)
        second = sum(times[:2]) / 2
        if not gate.clap(second):
            raise RuntimeError("Falló la secuencia simulada.")
        if gate.phrase(profile["phrases"][0], second + gate.window / 2):
            title = profile.get("name") or PROJECT_NAME
            print(f"{title} · Activación simulada")
            if args.workspace:
                restore_confirmed_workspace(False)
            else:
                dispatch(items, False)
    elif args.mode in ("listen", "diagnose"):
        listen(profile, gate, items, args.launch, args.device, args.mode == "diagnose",
               args.calibrate, args.debug_voice, args.workspace, args.unlock_trial)
    else:
        print("Ingresá + para cada aplauso, luego la frase. Salí con /salir.")
        while True:
            value = input("> ").strip()
            now = time.monotonic()
            if value == "/salir":
                break
            if value == "+":
                if gate.clap(now):
                    print("Decí la frase.")
            elif gate.phrase(value, now):
                dispatch(items, args.launch)


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        pass
    except (OSError, ImportError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        sys.exit(str(exc))
