#!/usr/bin/env python3
"""PIKA: streaming speech -> finished lines of text.

Each audio source ("me" = microphone, "them" = system/call audio) gets its own
sherpa-onnx streaming recognizer stream, so overlapping voices stay separate.
Line endings come from the recognizer's own endpoint detection: a pause ends a
line. No audio is ever written to disk.
"""

import argparse
import json
import re
import os
import queue
import select
import signal
import subprocess
import sys
import threading
import difflib
import time
from collections import deque
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import sherpa_onnx
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import vocabulary  # noqa: E402  words PIKA should know (~/.pika/vocabulary.json)

SAMPLE_RATE = 16000
BLOCK = 1600  # 0.1 s


EVENTS_ON = False
_event_lock = threading.Lock()


def event(obj):
    """One JSON object per line on stdout: the control page's feed."""
    if not EVENTS_ON:
        return
    with _event_lock:
        try:
            print(json.dumps(obj, ensure_ascii=False), flush=True)
        except (BrokenPipeError, ValueError):
            pass


UTT_MAX = 30          # seconds of a line's audio held in memory (never written anywhere)


def sentence_case(text):
    """This model emits ALL CAPS with no punctuation; caps carry no information."""
    text = text.lower()
    text = re.sub(r"\bi\b", "I", text)
    return text[:1].upper() + text[1:]


def log(msg):
    print(f"[pika] {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- pidfile

def running_instance(pidfile):
    """Return the pid of a live capture.py from pidfile, else None.

    Checks the command line too: a bare pid can have been recycled by an
    unrelated process, and we must never signal something that is not ours.
    """
    try:
        pid = int(Path(pidfile).read_text().strip())
    except (OSError, ValueError):
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    try:
        cmd = subprocess.run(["ps", "-p", str(pid), "-o", "command="],
                             capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return None
    return pid if "capture.py" in cmd else None


def write_pidfile(pidfile):
    p = Path(pidfile).expanduser()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(str(os.getpid()))


def clear_pidfile(pidfile):
    try:
        Path(pidfile).expanduser().unlink()
    except OSError:
        pass


# ---------------------------------------------------------------- model

def find_model_files(model_dir, int8=False):
    d = Path(model_dir).expanduser()
    if not d.is_dir():
        raise SystemExit(f"model dir not found: {d}")

    def pick(kind):
        found = sorted(p for p in d.glob(f"{kind}*.onnx"))
        int8s = [p for p in found if ".int8." in p.name]
        plain = [p for p in found if ".int8." not in p.name]
        chosen = (int8s or plain) if int8 else (plain or int8s)
        if not chosen:
            raise SystemExit(f"no {kind}*.onnx in {d}")
        return str(chosen[0])

    tokens = d / "tokens.txt"
    if not tokens.is_file():
        raise SystemExit(f"no tokens.txt in {d}")
    return pick("encoder"), pick("decoder"), pick("joiner"), str(tokens)


def build_recognizer(model_dir, int8, threads, trailing_silence):
    enc, dec, join, tokens = find_model_files(model_dir, int8)
    log(f"model: {Path(model_dir).name} ({'int8' if '.int8.' in enc else 'fp32'})")
    # Nudge the live model towards the vocabulary's terms (costs almost no CPU).
    hot = None
    try:
        hot = vocabulary.hotwords(tokens, Path.home() / ".pika" / "hotwords.txt")
    except Exception as e:                   # a bad vocabulary must never stop capture
        log(f"vocabulary: {e}")
    decode = dict(decoding_method="modified_beam_search", max_active_paths=4,
                  hotwords_file=hot, hotwords_score=1.5) if hot else dict(decoding_method="greedy_search")
    if hot:
        log(f"vocabulary: live model nudged towards {sum(1 for _ in open(hot))} terms")
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        tokens=tokens,
        encoder=enc,
        decoder=dec,
        joiner=join,
        num_threads=threads,
        sample_rate=SAMPLE_RATE,
        feature_dim=80,
        **decode,
        provider="cpu",
        enable_endpoint_detection=True,
        rule1_min_trailing_silence=2.4,
        rule2_min_trailing_silence=trailing_silence,
        rule3_min_utterance_length=300,
    )


class Refiner:
    """Second pass: when a line ends, its audio (in memory only) is transcribed again
    by a stronger offline model (NVIDIA Parakeet TDT 0.6B v2). Live words still come
    from the fast streaming model; the line that is kept comes from this one, with
    punctuation and capitals. Both sources share it, one line at a time."""

    def __init__(self, model_dir, threads=2):
        d = Path(model_dir).expanduser()
        def one(kind):
            found = sorted(d.glob(f"{kind}*.onnx"))
            if not found:
                raise FileNotFoundError(f"no {kind}*.onnx in {d}")
            return str(found[0])
        self.rec = sherpa_onnx.OfflineRecognizer.from_transducer(
            encoder=one("encoder"), decoder=one("decoder"), joiner=one("joiner"),
            tokens=str(d / "tokens.txt"), num_threads=threads, sample_rate=SAMPLE_RATE,
            feature_dim=80, decoding_method="greedy_search", model_type="nemo_transducer")
        self.lock = threading.Lock()
        self.name = d.name

    def text(self, audio):
        with self.lock:
            st = self.rec.create_stream()
            st.accept_waveform(SAMPLE_RATE, audio)
            self.rec.decode_stream(st)
            return fix_terms(" ".join(st.result.text.split()))


# Product names the speech models spell as ordinary words. Only unambiguous ones.
TERMS = [(re.compile(p, re.I), r) for p, r in (
    (r"\bextra ?db\b", "XtraDB"), (r"\bextra ?backup\b", "XtraBackup"),
    (r"\bper ?cona\b", "Percona"), (r"\bpost ?gres ?q ?l\b", "PostgreSQL"),
    (r"\bmongo ?db\b", "MongoDB"), (r"\bval ?key\b", "Valkey"), (r"\bmy ?sql\b", "MySQL"),
)]


def fix_terms(text):
    for pat, rep in TERMS:
        text = pat.sub(rep, text)
    try:
        return vocabulary.fix(text)          # the user's own terms, re-read when edited
    except Exception:
        return text


def build_refiner(model_dir, threads=2):
    if not Path(model_dir).expanduser().is_dir():
        log("second pass: model not installed, using live text only")
        return None
    try:
        r = Refiner(model_dir, threads)
    except Exception as e:                  # a broken download must not stop capture
        log(f"second pass: could not load ({e}); using live text only")
        return None
    log(f"second pass: {r.name}")
    return r


def build_vad(model_path, threads=1):
    """Silero or TEN VAD, whichever file was given. Both ship with sherpa-onnx."""
    path = Path(model_path).expanduser()
    if not path.is_file():
        raise SystemExit(f"VAD model not found: {path}")
    cfg = sherpa_onnx.VadModelConfig()
    sub = cfg.ten_vad if "ten" in path.name.lower() else cfg.silero_vad
    sub.model = str(path)
    sub.threshold = 0.5
    sub.min_speech_duration = 0.1
    sub.min_silence_duration = 0.25
    cfg.sample_rate = SAMPLE_RATE
    cfg.num_threads = threads
    cfg.provider = "cpu"
    log(f"vad: {path.name}")
    return sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=10)


# ---------------------------------------------------------------- output

ECHO_WORD = re.compile(r"[a-z0-9']+")


def _echo_words(text):
    return [w.strip("'") for w in ECHO_WORD.findall(text.lower()) if w.strip("'")]


def is_echo(me_text, me_t, them):
    """A microphone line that is the call coming back out of the Mac's speakers (no headset).
    It starts within 1.2 s of a call line and at least 60% of its words (4 or more) are that line's, in order.
    Replies are never this close: on real calls a reply starts 1.3 s or more after what it answers."""
    a = _echo_words(me_text)
    if len(a) < 4:
        return False
    for t, b in them:
        if abs(me_t - t) > 1.2 or not b:
            continue
        m = difflib.SequenceMatcher(None, a, b, autojunk=False)
        if sum(x.size for x in m.get_matching_blocks()) / len(a) >= 0.6:
            return True
    return False


class Emitter:
    """Appends one flushed JSON line per finished utterance. Mode 0600.
    Microphone lines wait a moment before they're written, so a line that only echoes the call
    (speakers, no headset) can be dropped instead of appearing twice."""

    HOLD = 2.5                                   # seconds a mic line waits for the call's copy of it

    def __init__(self, path, session, also_stdout, raw_case=False):
        self.them = deque(maxlen=40)             # (t, words) of recent call lines
        self.held = []                           # [(release time, rec)] mic lines waiting
        self.echoes = 0
        self.session = session
        self.also_stdout = also_stdout
        self.raw_case = raw_case
        self.lock = threading.Lock()
        self.fh = None
        if path is not None:
            p = Path(path).expanduser()
            p.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(p.parent, 0o700)
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            os.fchmod(fd, 0o600)
            self.fh = os.fdopen(fd, "a", encoding="utf-8")
            log(f"writing lines to {p}")
        threading.Thread(target=self._release_loop, daemon=True).start()

    def _drop_echo(self, rec):
        self.echoes += 1
        log(f"dropped [me] echo of the call: {rec['text'][:60]}")
        event({"type": "dropped", "speaker": "me", "text": rec["text"], "reason": "echo of the call"})

    def _release_loop(self):
        while True:
            time.sleep(0.25)
            now, due = time.monotonic(), []
            with self.lock:
                keep = []
                for when, rec in self.held:
                    (due if when <= now else keep).append((when, rec))
                self.held = keep
            for _, rec in due:
                self._write(rec)

    def emit(self, t, text, speaker, voice=None, cased=False):
        if not self.raw_case and not cased:
            text = sentence_case(text)
        text = fix_terms(text)
        rec = {
            "t": round(t, 2),
            "text": text,
            "speaker": speaker,
            "final": True,
            "session": self.session,
        }
        if voice:
            rec["voice"] = voice
        if speaker == "them":
            with self.lock:
                self.them.append((rec["t"], _echo_words(text)))
                them, waiting = list(self.them), self.held
                echoed = [h for h in waiting if is_echo(h[1]["text"], h[1]["t"], them)]
                self.held = [h for h in waiting if h not in echoed]
            for _, r in echoed:
                self._drop_echo(r)
        elif speaker == "me":
            with self.lock:
                them = list(self.them)
            if is_echo(text, rec["t"], them):
                self._drop_echo(rec)
                return
            with self.lock:
                self.held.append((time.monotonic() + self.HOLD, rec))
            return
        self._write(rec)

    def _write(self, rec):
        event(dict(rec, type="final"))
        line = json.dumps(rec, ensure_ascii=False)
        speaker, t, text = rec["speaker"], rec["t"], rec["text"]
        with self.lock:
            if self.fh is not None:
                self.fh.write(line + "\n")
                self.fh.flush()
            if self.also_stdout:
                print(f"{speaker:>5} {t:7.2f}  {text}", file=sys.stdout, flush=True)

    def close(self):
        with self.lock:
            held, self.held = self.held, []
        for _, rec in held:                       # stopping: write what was still waiting
            self._write(rec)
        if self.echoes:
            log(f"dropped {self.echoes} microphone lines that echoed the call (no headset?)")
        with self.lock:
            if self.fh is not None:
                self.fh.close()
                self.fh = None


# ---------------------------------------------------------------- voices

class Voices:
    """Tells voices apart within one source: Voice 1, 2, 3 ... for this capture run.

    Each finished line's audio (held in memory only, dropped right after) becomes a
    speaker embedding; it joins the closest voice heard so far, or starts a new one.
    Nothing about a voice is written anywhere, so numbers restart with each run."""

    MAX = 8

    def __init__(self, extractor, threshold, min_seconds):
        self.ex = extractor
        self.threshold = threshold
        self.min_samples = int(min_seconds * SAMPLE_RATE)
        self.new_samples = int(2.0 * SAMPLE_RATE)     # a new voice needs a line this long
        self.sums = []          # running sum of unit embeddings per voice
        self.counts = []

    def assign(self, samples):
        if self.ex is None or samples is None or len(samples) < self.min_samples:
            return None
        try:
            st = self.ex.create_stream()
            st.accept_waveform(SAMPLE_RATE, samples)
            st.input_finished()
            if not self.ex.is_ready(st):
                return None
            e = np.asarray(self.ex.compute(st), dtype=np.float32)
        except Exception as err:
            log(f"voices: {err}")
            return None
        n = float(np.linalg.norm(e))
        if not n:
            return None
        e /= n
        best, score = None, -1.0
        for i, sm in enumerate(self.sums):
            c = float(np.dot(e, sm / np.linalg.norm(sm)))
            if c > score:
                best, score = i, c
        new = best is None or (score < self.threshold and len(self.sums) < self.MAX)
        if new and best is not None and len(samples) < self.new_samples:
            return best + 1                  # too short to be sure it's someone new: nearest voice
        if new:
            self.sums.append(e.copy()); self.counts.append(1)
            return len(self.sums)
        self.sums[best] += e; self.counts[best] += 1
        return best + 1


def build_voices(model, threads=1):
    path = Path(model).expanduser()
    if not path.is_file():
        log(f"no voice model at {path}; lines will not be split by voice")
        return None
    cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(path), num_threads=threads)
    if not cfg.validate():
        log("voice model config is not valid; lines will not be split by voice")
        return None
    return sherpa_onnx.SpeakerEmbeddingExtractor(cfg)


# ---------------------------------------------------------------- source

PAUSED = threading.Event()        # set by SIGUSR1 (pause), cleared by SIGUSR2 (resume)


class SourceWorker(threading.Thread):
    """One audio source -> one recognizer stream -> finished lines."""

    def __init__(self, name, recognizer, emitter, show_partials,
                 vad=None, min_speech=0.3, min_conf=None, voices=None, refiner=None):
        super().__init__(name=f"src-{name}", daemon=True)
        self.name_ = name
        self.recognizer = recognizer
        self.vad = vad
        self.min_speech_samples = int(min_speech * SAMPLE_RATE)
        self.min_conf = min_conf
        self.speech_samples = 0
        self.dropped = 0
        self.emitter = emitter
        self.show_partials = show_partials
        self.q = queue.Queue()
        self.stream = recognizer.create_stream()
        self.samples_fed = 0
        self.first_text_sample = None
        self.last_partial = ""
        self.ready = threading.Event()
        self.failed = None
        self.voices = voices
        self.refiner = refiner
        self.keep_audio = voices is not None or refiner is not None
        self.utt = []                 # this line's audio, in memory only (voices, second pass)
        self.utt_from = 0             # sample index where self.utt begins
        self.line_start = 0           # sample index where the current line's audio began

    def feed(self, samples):
        if PAUSED.is_set():           # paused: the audio is dropped unheard
            return
        self.q.put(samples)

    def flush(self):
        """Pausing: a little silence so the line being spoken ends and is written."""
        self.q.put(np.zeros(int(1.5 * SAMPLE_RATE), dtype=np.float32))

    def finish(self):
        self.q.put(None)

    # -- internals

    def _drain_decode(self):
        while self.recognizer.is_ready(self.stream):
            self.recognizer.decode_stream(self.stream)
        return self.recognizer.get_result(self.stream).strip()

    def _partial(self, text):
        if text == self.last_partial:
            return
        self.last_partial = text
        event({"type": "partial", "speaker": self.name_, "text": fix_terms(sentence_case(text))})
        if self.show_partials:
            sys.stderr.write(f"\r\033[K{self.name_}> {text}")
            sys.stderr.flush()

    def _confidence(self):
        """Mean per-token log-probability of the utterance just decoded.
        Real speech sits near -0.3 to -0.5; words invented over non-speech
        sound fall well below -1. Must be read before the stream is reset."""
        try:
            d = json.loads(self.recognizer.get_result_as_json_string(self.stream))
            ys = d.get("ys_probs") or []
            return sum(ys) / len(ys) if ys else None
        except Exception:
            return None

    def _gate(self, text):
        """The recognizer will put words to almost any sound. The VAD decides
        whether this stretch of audio was speech at all; too little, and the
        line is noise the recognizer guessed at, so it never reaches the file."""
        reason = None
        if self.vad is not None and self.speech_samples < self.min_speech_samples:
            reason = f"no speech ({self.speech_samples / SAMPLE_RATE:.2f}s)"
        elif self.min_conf is not None and self.refiner is None:
            conf = self._confidence()
            if conf is not None and conf < self.min_conf:
                reason = f"low confidence ({conf:.2f})"
        if reason:
            self.dropped += 1
            log(f"dropped [{self.name_}] {reason}: {text[:60]}")
            event({"type": "dropped", "speaker": self.name_,
                   "text": text, "reason": reason})
            if self.show_partials:
                sys.stderr.write("\r\033[K")
                sys.stderr.flush()
            self.last_partial = ""
            return
        self._finish_line(text)

    def _finish_line(self, text):
        cased = False
        whole = self.utt_from == self.line_start          # no audio trimmed off the front
        if self.refiner is not None and self.utt and whole:
            try:
                better = self.refiner.text(np.concatenate(self.utt))
            except Exception as e:
                better = None
                log(f"second pass failed [{self.name_}]: {e}")
            if better == "":                    # the stronger model heard no words
                self.dropped += 1
                log(f"dropped [{self.name_}] no words on second pass: {text[:60]}")
                event({"type": "dropped", "speaker": self.name_, "text": text,
                       "reason": "no words on second pass"})
                event({"type": "partial", "speaker": self.name_, "text": ""})
                self.last_partial = ""
                self.first_text_sample = None
                return
            if better:
                text, cased = better, True
        event({"type": "partial", "speaker": self.name_, "text": ""})
        if self.show_partials and self.last_partial:
            sys.stderr.write("\r\033[K")
            sys.stderr.flush()
            self.last_partial = ""
        start = self.first_text_sample
        t = (start if start is not None else self.samples_fed) / SAMPLE_RATE
        voice = None
        if self.voices is not None and self.utt:
            audio = np.concatenate(self.utt)
            if start is not None:
                audio = audio[max(0, start - self.utt_from):]
            voice = self.voices.assign(audio)
        self.emitter.emit(t, text, self.name_, voice, cased=cased)
        self.first_text_sample = None

    def run(self):
        while True:
            chunk = self.q.get()
            if chunk is None:
                break
            n = len(chunk)
            if self.keep_audio:
                self.utt.append(chunk)
                while len(self.utt) > 1 and sum(len(c) for c in self.utt) > UTT_MAX * SAMPLE_RATE:
                    self.utt_from += len(self.utt.pop(0))      # keep at most UTT_MAX s
            self.stream.accept_waveform(SAMPLE_RATE, chunk)
            before = self.samples_fed
            self.samples_fed += n
            if self.vad is not None:
                self.vad.accept_waveform(chunk)
                while not self.vad.empty():
                    self.vad.pop()          # we want the flag, not the audio
                if self.vad.is_speech_detected():
                    self.speech_samples += n
            text = self._drain_decode()
            if text and self.first_text_sample is None:
                self.first_text_sample = before
            if text:
                self._partial(text)
            if self.recognizer.is_endpoint(self.stream):
                if text:
                    self._gate(text)
                self.recognizer.reset(self.stream)
                self.first_text_sample = None
                self.last_partial = ""
                self.speech_samples = 0
                self.utt = []
                self.utt_from = self.line_start = self.samples_fed

        # Ctrl-C: finish any speech still in progress, then exit.
        self.stream.input_finished()
        text = self._drain_decode()
        if text:
            self._gate(text)


# ---------------------------------------------------------------- mic

class MicInput:
    def __init__(self, worker, device=None):
        self.worker = worker
        self.device = device
        self.stream = None
        self.resample_from = None

    def _callback(self, indata, frames, time_info, status):
        if status:
            pass  # over/underflows are survivable; never drop the stream
        mono = indata[:, 0].astype(np.float32, copy=True)
        if self.resample_from:
            src, dst = self.resample_from, SAMPLE_RATE
            want = int(round(len(mono) * dst / src))
            if want > 0:
                xp = np.arange(len(mono), dtype=np.float32)
                x = np.linspace(0, len(mono) - 1, want, dtype=np.float32)
                mono = np.interp(x, xp, mono).astype(np.float32)
        if not self.worker.ready.is_set():
            self.worker.ready.set()
        self.worker.feed(mono)

    def start(self):
        dev = self.device
        info = sd.query_devices(dev, "input") if dev is not None else sd.query_devices(kind="input")
        name = info["name"]
        try:
            self.stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                blocksize=BLOCK, device=dev, callback=self._callback,
            )
            self.stream.start()
        except Exception:
            rate = int(info["default_samplerate"])
            self.resample_from = rate
            self.stream = sd.InputStream(
                samplerate=rate, channels=1, dtype="float32",
                blocksize=int(rate / 10), device=dev, callback=self._callback,
            )
            self.stream.start()
            log(f"mic opened at {rate} Hz, resampling to 16 kHz")
        return name

    def stop(self):
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None


# ---------------------------------------------------------------- system audio

class PipeInput:
    """The Mac's own sound, via the ScreenCaptureKit helper on a pipe.

    ScreenCaptureKit sends nothing at all while nothing is playing. If we only
    fed it what arrives, the recognizer would never see the trailing silence
    that ends an utterance, and the last line before the quiet would hang
    unfinished for ever. So a pacer thread tops the stream up with real zeros
    whenever the audio we have handed over falls behind the wall clock.
    """

    QUIET_AFTER = 0.5     # s with no audio at all before we call it quiet
    MAX_FILL = 0.5        # s of zeros to insert at once

    def __init__(self, worker, helper):
        self.worker = worker
        self.helper = helper
        self.proc = None
        self.ready = threading.Event()
        self.errors = []
        self.stop_flag = threading.Event()
        self.t0 = None
        self.last_audio = None
        self.last_fill = None
        self.lock = threading.Lock()
        self.threads = []

    # -- feeding

    def _feed(self, samples, real):
        with self.lock:
            now = time.monotonic()
            if real:
                self.last_audio = now
            else:
                self.last_fill = now
            self.worker.feed(samples)

    def _quiet_for(self):
        """Seconds since anything was last handed to the recognizer.

        Measured from real arrivals, not from a wall-clock budget: a source
        that runs a shade slower than real time must never have zeros spliced
        into the middle of live speech.
        """
        with self.lock:
            if self.t0 is None:
                return 0.0
            mark = max(self.last_audio or self.t0, self.last_fill or 0.0)
            return time.monotonic() - mark

    # -- threads

    def _read_stderr(self):
        for raw in self.proc.stderr:
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            if "READY" in line:
                with self.lock:
                    self.t0 = time.monotonic()
                self.ready.set()
            elif "ERROR" in line:
                self.errors.append(line.split("ERROR", 1)[-1].strip())
                log(f"system-audio: {line}")

    def _read_stdout(self):
        fd = self.proc.stdout.fileno()
        buf = b""
        while not self.stop_flag.is_set():
            try:
                r, _, _ = select.select([fd], [], [], 0.1)
            except (OSError, ValueError):
                break
            if not r:
                continue
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break   # helper exited
            buf += data
            n = (len(buf) // 4) * 4
            if n:
                self._feed(np.frombuffer(buf[:n], dtype="<f4").copy(), real=True)
                buf = buf[n:]

    def _pace(self):
        while not self.stop_flag.is_set():
            self.stop_flag.wait(0.1)
            if not self.ready.is_set():
                continue
            quiet = self._quiet_for()
            if quiet >= self.QUIET_AFTER:
                fill = min(int(quiet * SAMPLE_RATE), int(self.MAX_FILL * SAMPLE_RATE))
                self._feed(np.zeros(fill, dtype=np.float32), real=False)

    # -- lifecycle

    def start(self):
        helper = Path(self.helper).expanduser()
        if not helper.is_file():
            raise RuntimeError(f"helper not built: {helper}")
        self.proc = subprocess.Popen(
            [str(helper)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        for fn in (self._read_stderr, self._read_stdout, self._pace):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self.threads.append(t)

    def wait_ready(self, timeout):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.ready.wait(0.2):
                return True
            if self.proc.poll() is not None:
                return False      # helper died; errors already collected
        return False

    def stop(self):
        self.stop_flag.set()
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    default_model = Path.home() / ".pika/models/sherpa-onnx-streaming-zipformer-en-2023-06-21"
    ap.add_argument("--model-dir", default=str(default_model))
    ap.add_argument("--int8", action="store_true", help="prefer int8 weights (faster, slightly worse)")
    ap.add_argument("--threads", type=int, default=2)
    ap.add_argument("--trailing-silence", type=float, default=0.8,
                    help="rule2_min_trailing_silence: pause that ends a line (0.6-1.2 s)")
    ap.add_argument("--out", default=str(Path.home() / ".pika/lines.jsonl"))
    ap.add_argument("--no-file", action="store_true", help="do not write the JSONL file")
    ap.add_argument("--stdout", action="store_true", help="also print finished lines to stdout")
    ap.add_argument("--raw-case", action="store_true", help="keep the model's ALL CAPS output")
    ap.add_argument("--paused", action="store_true",
                    help="start paused: audio is dropped unheard until resumed (a customer call waiting for Clari)")
    ap.add_argument("--events", action="store_true",
                    help="emit JSON events on stdout (used by the control page)")
    ap.add_argument("--mic-device", default=None)
    ap.add_argument("--no-mic", action="store_true")
    ap.add_argument("--no-system-audio", action="store_true",
                    help="do not capture the Mac's own sound (the 'them' source)")
    ap.add_argument("--helper", default=str(Path.home() / ".pika/bin/system-audio"))
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--vad", default=str(Path.home() / ".pika/models/silero_vad.onnx"),
                    help="VAD model gating whether a line was speech at all")
    ap.add_argument("--no-vad", action="store_true", help="transcribe every sound, as before")
    ap.add_argument("--min-speech", type=float, default=0.3,
                    help="seconds of detected speech an utterance needs to be kept")
    ap.add_argument("--min-confidence", type=float, default=-1.2,
                    help="drop utterances whose mean token log-prob is below this; "
                         "-inf disables. Calibrated on few samples - tune on real meetings")
    ap.add_argument("--voice-model", default=str(Path.home() / ".pika/models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"),
                    help="speaker-embedding model that tells voices apart within a source")
    ap.add_argument("--no-voices", action="store_true", help="do not split lines by voice")
    ap.add_argument("--refine-model", default=str(Path.home() / ".pika/models/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"),
                    help="offline model that re-transcribes each finished line (second pass)")
    ap.add_argument("--no-refine", action="store_true", help="keep the live model's text only")
    ap.add_argument("--voice-threshold", type=float, default=0.45,
                    help="cosine similarity a line needs to join a voice already heard")
    ap.add_argument("--voice-min", type=float, default=1.0,
                    help="seconds of audio a line needs before its voice is guessed")
    ap.add_argument("--ready-timeout", type=float, default=10.0)
    ap.add_argument("--pidfile", default=str(Path.home() / ".pika/capture.pid"))
    ap.add_argument("--force", action="store_true",
                    help="start even if another capture.py appears to be running")
    args = ap.parse_args()
    if args.paused:
        PAUSED.set()                   # before any audio is read

    if args.list_devices:
        print(sd.query_devices())
        return 0

    other = None if args.force else running_instance(args.pidfile)
    if other is not None:
        log(f"FAILED: capture.py is already running as pid {other}; "
            f"stop it first (kill -INT {other}) or pass --force")
        return 2

    global EVENTS_ON
    EVENTS_ON = args.events
    show_partials = sys.stderr.isatty() and not args.events
    session = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    recognizer = build_recognizer(args.model_dir, args.int8, args.threads, args.trailing_silence)
    use_vad = not args.no_vad and Path(args.vad).expanduser().is_file()
    if not use_vad and not args.no_vad:
        log(f"no VAD model at {args.vad}; transcribing every sound")

    extractor = None if args.no_voices else build_voices(args.voice_model)
    refiner = None if args.no_refine else build_refiner(args.refine_model)

    def new_worker(name):
        return SourceWorker(name, recognizer, emitter, show_partials,
                            voices=(Voices(extractor, args.voice_threshold, args.voice_min)
                                    if extractor is not None else None),
                            vad=build_vad(args.vad) if use_vad else None,
                            min_speech=args.min_speech,
                            min_conf=(None if args.min_confidence == float("-inf")
                                      else args.min_confidence),
                            refiner=refiner)

    emitter = Emitter(None if args.no_file else args.out, session,
                      (args.stdout or args.no_file) and not args.events, args.raw_case)

    workers = []
    inputs = []
    failures = []

    if not args.no_mic:
        w = new_worker("me")
        mic = MicInput(w, int(args.mic_device) if (args.mic_device or "").isdigit() else args.mic_device)
        try:
            devname = mic.start()
            w.start()
            workers.append(w)
            inputs.append(mic)
            if w.ready.wait(args.ready_timeout):
                log(f"ready: me (microphone: {devname})")
                event({"type": "status", "event": "ready", "source": "me", "detail": devname})
            else:
                failures.append(f"me: no audio from '{devname}' within {args.ready_timeout:.0f}s")
        except Exception as e:
            failures.append(f"me: could not open microphone ({e})")

    if not args.no_system_audio:
        w = new_worker("them")
        pipe = PipeInput(w, args.helper)
        try:
            pipe.start()
            if pipe.wait_ready(max(args.ready_timeout, 20.0)):
                w.start()
                workers.append(w)
                inputs.append(pipe)
                log("ready: them (system audio via ScreenCaptureKit)")
                event({"type": "status", "event": "ready", "source": "them",
                       "detail": "ScreenCaptureKit"})
            else:
                pipe.stop()
                why = "; ".join(pipe.errors) or "no READY from the helper in time"
                failures.append(f"them: {why}")
        except Exception as e:
            failures.append(f"them: could not start system audio ({e})")

    for f in failures:
        log(f"FAILED {f}")
        src, _, why = f.partition(": ")
        event({"type": "status", "event": "failed", "source": src, "detail": why})
    if not workers:
        log("no inputs are running; exiting")
        return 1

    write_pidfile(args.pidfile)

    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    toggles = queue.Queue()
    signal.signal(signal.SIGUSR1, lambda *_: toggles.put(True))
    signal.signal(signal.SIGUSR2, lambda *_: toggles.put(False))

    live = ",".join(w.name_ for w in workers)
    log(f"pid {os.getpid()}")
    log(f"listening session={session} sources={live} pid={os.getpid()} - Ctrl-C to stop.")
    event({"type": "status", "event": "listening", "session": session,
           "sources": [w.name_ for w in workers], "pid": os.getpid()})
    if PAUSED.is_set():                # started paused: say so after "listening" (which means unpaused)
        log("paused: audio is dropped until resumed")
        event({"type": "status", "event": "paused"})
    try:
        while not stop.is_set():
            try:
                pause = toggles.get(timeout=0.2)
            except queue.Empty:
                continue
            if pause and not PAUSED.is_set():
                PAUSED.set()
                for w in workers:
                    w.flush()
                log("paused: audio is dropped until resumed")
                event({"type": "status", "event": "paused"})
            elif not pause and PAUSED.is_set():
                PAUSED.clear()
                log("resumed")
                event({"type": "status", "event": "resumed"})
    finally:
        if show_partials:
            sys.stderr.write("\r\033[K")
        log("stopping; finishing the last line...")
        for i in inputs:
            i.stop()
        for w in workers:
            w.finish()
        for w in workers:
            w.join(timeout=15)
        dropped = sum(w.dropped for w in workers)
        if dropped:
            log(f"{dropped} line(s) dropped as non-speech by the VAD")
        emitter.close()
        clear_pidfile(args.pidfile)
        event({"type": "status", "event": "stopped"})
        log("stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
