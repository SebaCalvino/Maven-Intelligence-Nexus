from array import array
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
import launcher
from launcher import Gate, Pulse, ROOT, targets, validate_profile


class LauncherTests(unittest.TestCase):
    def test_doctor_reports_configuration_without_launching(self):
        output = StringIO()
        with (patch.object(sys, "argv", ["launcher.py", "doctor"]),
              patch.object(launcher, "dispatch") as dispatch,
              patch.object(launcher, "restore_confirmed_workspace") as restore,
              redirect_stdout(output)):
            launcher.main()
        self.assertIn("Perfil válido:", output.getvalue())
        self.assertIn("Workspace válido:", output.getvalue())
        self.assertIn("Modelo local:", output.getvalue())
        dispatch.assert_not_called()
        restore.assert_not_called()

    def test_doctor_reports_edge_and_remaining_chrome_dependency(self):
        output = StringIO()
        config = {"windows_web_browser": "edge", "open_dot": True}
        with (patch.object(sys, "argv", ["launcher.py", "doctor"]),
              patch.object(sys, "platform", "win32"),
              patch("workspace_common.workspace_settings", return_value=config),
              patch("restore_workspace.browser_path", side_effect=lambda name: Path(f"{name}.exe")) as found,
              redirect_stdout(output)):
            launcher.main()
        self.assertEqual([call.args[0] for call in found.call_args_list], ["edge", "chrome"])
        self.assertIn("Navegador web encontrado: edge.exe", output.getvalue())
        self.assertIn("Chrome para Dot/perfiles: chrome.exe", output.getvalue())

    def test_profile_rejects_wrong_json_types(self):
        for changes in ({"min_gap": True}, {"threshold": True},
                        {"phrases": "Maven, volví"}, {"destinations": "claude"},
                        {"phrases": []}, {"model": None}, {"model": ""},
                        {"model": "bad\nname"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_profile({**self.profile, **changes})
        with self.assertRaises(ValueError):
            validate_profile([])

    def test_local_model_can_use_absolute_or_relative_directory(self):
        from tempfile import TemporaryDirectory
        from launcher import model_location

        with TemporaryDirectory() as directory:
            self.assertEqual(model_location({"model": directory}), Path(directory))
        self.assertEqual(model_location({"model": "my-model"}), ROOT / "my-model")

    def test_custom_hotword_guides_voice_recognition(self):
        import numpy as np
        from types import SimpleNamespace
        from launcher import confirm_voice

        profile = {**self.profile, "phrases": ["Orion, estoy listo"], "hotword": "Orion"}
        gate = Gate(profile)
        gate.clap(0)
        gate.clap(.3)
        model = SimpleNamespace(transcribe=Mock(return_value=([SimpleNamespace(text="Orion, estoy listo")], None)))
        with redirect_stdout(StringIO()):
            self.assertTrue(confirm_voice(model, np.array([0.1, -0.1]), gate, 1, False))
        self.assertEqual(model.transcribe.call_args.kwargs["hotwords"], "Orion")
        self.assertEqual(gate.hotword, "Orion")
        self.assertIsNone(Gate({**profile, "hotword": None}).hotword)
        with self.assertRaises(ValueError):
            validate_profile({**profile, "hotword": 123})

    def test_voice_language_can_be_selected_or_detected(self):
        import numpy as np
        from types import SimpleNamespace
        from launcher import confirm_voice

        for language in ("en", None):
            with self.subTest(language=language):
                profile = {**self.profile, "phrases": ["Orion, ready"],
                           "hotword": "Orion", "language": language}
                validate_profile(profile)
                gate = Gate(profile)
                gate.clap(0)
                gate.clap(.3)
                model = SimpleNamespace(transcribe=Mock(return_value=(
                    [SimpleNamespace(text="Orion, ready")], None)))
                with redirect_stdout(StringIO()):
                    self.assertTrue(confirm_voice(model, np.array([0.1]), gate, 1, False))
                self.assertEqual(model.transcribe.call_args.kwargs["language"], language)
        for invalid in (123, "english", "EN", "en-US", ""):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_profile({**self.profile, "language": invalid})

    def test_configured_alias_matches_only_after_activation_claps(self):
        profile = {**self.profile, "phrases": ["Orion, ready"],
                   "phrase_aliases": ["Orient ready"]}
        validate_profile(profile)
        gate = Gate(profile)
        self.assertFalse(gate.phrase("Orient ready", 0))
        gate.clap(0)
        gate.clap(.3)
        self.assertTrue(gate.phrase("Orient ready", 1))
        for aliases in ("Orient ready", [""], [42], ["x"] * 33):
            with self.subTest(aliases=aliases), self.assertRaises(ValueError):
                validate_profile({**profile, "phrase_aliases": aliases})
        for aliases in (["ORION ready!"], ["Orient ready", "orient, ready"]):
            with self.subTest(duplicates=aliases), self.assertRaisesRegex(ValueError, "distintas"):
                validate_profile({**profile, "phrase_aliases": aliases})

    def setUp(self):
        self.profile = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8-sig"))
        self.g = Gate(self.profile)

    def pair(self, start=0):
        self.g.clap(start)
        self.assertTrue(self.g.clap(start + .3))

    def test_both_phrases_and_cooldown(self):
        self.pair()
        self.assertTrue(self.g.phrase("MAVEN VOLVÍ", 1))
        self.assertFalse(self.g.phrase("Maven volví", 2))
        self.g.clap(3)
        self.assertFalse(self.g.clap(3.3))
        self.pair(18)
        self.assertTrue(self.g.phrase("Maven, enciéndete", 19))

    def test_maven_confirmation_matches_known_spellings_after_two_claps(self):
        for transcript in ("Maven Bolví.", "MAVEN BOLVI", "Maven, enciendete."):
            with self.subTest(transcript=transcript):
                self.g = Gate(self.profile)
                self.assertFalse(self.g.phrase(transcript, 0))
                self.pair()
                self.assertTrue(self.g.phrase(transcript, 1))
        for transcript in ("Manuel Bolví.", "Maven, por mí.", "Maven",
                           "Hola, Maven volví.", "Hola, esta es una prueba."):
            with self.subTest(transcript=transcript):
                self.g = Gate(self.profile)
                self.pair()
                self.assertFalse(self.g.phrase(transcript, 1))

    def test_back_confirmation_and_observed_transcription(self):
        for phrase in ("Maven, estoy de vuelta.", "Maven estoy de cuenta"):
            with self.subTest(phrase=phrase):
                self.g = Gate(self.profile)
                self.assertFalse(self.g.phrase(phrase, 0))
                self.pair()
                self.assertTrue(self.g.phrase(phrase, 1))
        for phrase in ("Estoy de vuelta", "Manuel estoy de cuenta", "Maven, estoy de compras"):
            with self.subTest(phrase=phrase):
                self.g = Gate(self.profile)
                self.pair()
                self.assertFalse(self.g.phrase(phrase, 1))
        disabled = dict(self.profile, phrases=["Maven, volví"])
        self.g = Gate(disabled)
        self.pair()
        self.assertFalse(self.g.phrase("Maven estoy de cuenta", 1))

    def test_single_or_speech_first(self):
        self.assertFalse(self.g.phrase("Maven volví", 0))
        self.g.clap(1)
        self.assertFalse(self.g.phrase("Maven volví", 1.2))

    def test_echo_and_distant_clap(self):
        self.g.clap(0)
        self.assertFalse(self.g.clap(.04))
        self.assertFalse(self.g.clap(2))

    def test_silence_wrong_phrase_and_deadline(self):
        self.pair()
        self.assertFalse(self.g.phrase("creo que Maven volví", 1))
        self.assertFalse(self.g.phrase("Maven volví", self.g.deadline))

    def test_signal(self):
        silence = [0] * 160
        impulse = [10000] + [0] * 159
        for frame, count, expected in [(impulse, 1, True), (impulse, 12, False),
                                       ([9000, -9000] * 80, 4, False), ([400] * 160, 1, False)]:
            with self.subTest(count=count, expected=expected):
                detector = Pulse(6500)
                hits = [detector.feed(s) for s in [silence]*6 + [frame]*count + [silence]*6]
                self.assertEqual(sum(hits), int(expected))

    def test_target_validation(self):
        for destination in ("file:///anything", "javascript:alert(1)",
                            "http://example.com", "https://user:pass@example.com/",
                            "https://example.com\\@evil.com/", "https://example.com/\nnext"):
            with self.subTest(destination=destination), self.assertRaises(ValueError):
                targets({"destinations": [destination]})

    def test_custom_https_destinations_keep_their_urls(self):
        items = targets({"destinations": ["claude", "https://github.com/example/repo?tab=readme",
                                          "https://example.org/docs#setup"]})
        self.assertEqual(items, [("Claude Desktop", "claude://"),
                                 ("github.com", "https://github.com/example/repo?tab=readme"),
                                 ("example.org", "https://example.org/docs#setup")])

    def test_microphone_can_be_selected_by_unique_name(self):
        from launcher import resolve_input_device

        audio = Mock()
        audio.query_devices.return_value = [
            {"name": "Built-in Microphone", "max_input_channels": 2},
            {"name": "USB Microphone", "max_input_channels": 1},
            {"name": "USB Microphone Pro", "max_input_channels": 1},
            {"name": "USB Speakers", "max_input_channels": 0},
        ]
        self.assertEqual(resolve_input_device(audio, "usb microphone pro"), 2)
        self.assertEqual(resolve_input_device(audio, "built-in"), 0)
        self.assertEqual(resolve_input_device(audio, "1"), 1)
        self.assertIsNone(resolve_input_device(audio, None))
        for selector in ("usb", "missing", "-1", "", True):
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                resolve_input_device(audio, selector)


class DiagnosticTests(unittest.TestCase):
    def test_calibration(self):
        from launcher import suggested_threshold
        self.assertEqual(suggested_threshold([100]*200, [900,1000,1100]), 550)
        self.assertIsNone(suggested_threshold([100]*200, [110,120,30000]))

    def test_meter_pair_and_rejections(self):
        from launcher import diagnose

        profile = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8-sig"))
        for rate, channels in ((16000, 1), (44100, 1), (48000, 2)):
            with self.subTest(rate=rate, channels=channels):
                blocksize = rate // 100
                silence = [0] * blocksize * channels
                low = [50] * blocksize * channels
                hit = silence.copy()
                hit[channels - 1] = 10000
                sustained = [9000] * blocksize * channels
                blocks = iter([silence]*50 + [low]*50 + [hit] + [silence]*8 +
                              [hit] + [silence]*22 + [hit] + [silence]*10 +
                              [sustained]*12 + [silence]*5)

                class Stream:
                    def read(self, size):
                        assert size == blocksize
                        return array("h", next(blocks)).tobytes(), False

                output = StringIO()
                with redirect_stdout(output), self.assertRaises(StopIteration):
                    diagnose(Stream(), profile, Gate(profile), rate, blocksize, channels)
                for label in ("silencio digital", "bajo el umbral", "Primer aplauso",
                              "Intervalo corto (0.09 s)", "Par aceptado: intervalo=0.32 s",
                              "sonido sostenido", "RMS=50"):
                    self.assertIn(label, output.getvalue())

    def test_calibration_duration(self):
        from launcher import calibrate

        class Stream:
            frames = 0

            def read(self, size):
                assert size == 480
                self.frames += size
                peak = 100 if self.frames <= 96000 else 1100
                return array("h", [peak] * size).tobytes(), False

        stream = Stream()
        with redirect_stdout(StringIO()):
            self.assertEqual(calibrate(stream, 48000, 480), 600)
        self.assertEqual(stream.frames, 48000 * 6.5)

    def test_native_format_and_channel_fallback(self):
        from launcher import capture_format

        class Audio:
            class PortAudioError(Exception):
                pass

            def query_devices(self, device, kind):
                return {"index": device, "name": "Intel", "default_samplerate": 48000.0,
                        "max_input_channels": 4}

            def check_input_settings(self, *, device, samplerate, channels, dtype):
                self.calls.append((device, samplerate, channels, dtype))
                if channels != self.accept:
                    raise self.PortAudioError("Unsupported")

        audio = Audio()
        audio.calls = []
        audio.accept = 2
        _, settings = capture_format(audio, 15)
        self.assertEqual(audio.calls, [(15, 48000, 1, "int16"), (15, 48000, 2, "int16")])
        self.assertEqual(settings["channels"], 2)
        audio.accept = 0
        with self.assertRaisesRegex(ValueError, "Intel.*48000 Hz"):
            capture_format(audio, 15)

    def test_mono_resampling_preserves_duration_and_tone(self):
        import numpy as np
        from launcher import whisper_samples

        for rate in (8000, 16000, 44100, 48000):
            with self.subTest(rate=rate):
                times = np.arange(rate // 2) / rate
                signal = (12000 * np.sin(2 * np.pi * 1000 * times)).astype(np.int16)
                stereo = np.column_stack([np.zeros_like(signal), signal])
                result = whisper_samples(stereo.tobytes(), rate, 2)
                self.assertEqual(result.shape, (8000,))
                self.assertEqual(result.dtype, np.float32)
                self.assertEqual(abs(np.fft.rfft(result)).argmax(), 500)
                self.assertAlmostEqual(result.max(), 6000 / 32768, delta=.01)


class VoiceDiagnosticTests(unittest.TestCase):
    def test_reports_empty_unmatched_and_confirmed_voice(self):
        import numpy as np
        from types import SimpleNamespace
        from launcher import confirm_voice

        profile = json.loads((ROOT / "profile.example.json").read_text(encoding="utf-8-sig"))
        samples = np.array([.25, -.25], dtype=np.float32)
        cases = (
            ("", False, True, "sin voz reconocida"),
            ("Una frase privada de prueba", False, True, "Una frase privada de prueba"),
            ("Una frase privada de prueba", False, False, "no confirmó"),
            (profile["phrases"][0], True, True, "Frase confirmada"),
        )
        for value, accepted, debug, expected in cases:
            with self.subTest(accepted=accepted, debug=debug, expected=expected):
                gate = Gate(profile)
                gate.clap(0)
                gate.clap(.3)
                model = SimpleNamespace(
                    transcribe=lambda *args, **kwargs: ([], None) if not value
                    else ([SimpleNamespace(text=value)], None)
                )
                output = StringIO()
                with redirect_stdout(output):
                    self.assertEqual(confirm_voice(model, samples, gate, 1, debug), accepted)
                self.assertIn(expected, output.getvalue())
                if debug:
                    self.assertIn("pico=8192", output.getvalue())
                else:
                    self.assertNotIn(value, output.getvalue())
