"""media_engine.py — local media measurement for Alpuris OS campaign cells.

Measures real creative assets (reels/statics/audio) with the local toolchain
(ffmpeg/ffprobe + numpy; Demucs & faster-whisper when installed) and bridges
the measured features into ``allenkids_scripts.run_script_cell`` as a script
profile, so market simulations run on measured pixels+audio instead of
hand-guessed attention/cta numbers.

Every returned dict carries a "measurements" block — never fabricate a value
a decoder could not produce.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path

__all__ = [
    "measure", "scene_changes", "extract_frames", "loudness", "silences",
    "music_signature", "transcribe", "separate_stems", "to_script_profile",
]


def _run(cmd: list[str], timeout: int = 180, binary: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=not binary, timeout=timeout)


# ---------------------------------------------------------------- video ----

def ffprobe_meta(path: str | Path) -> dict:
    p = _run(["ffprobe", "-v", "quiet", "-print_format", "json",
              "-show_streams", "-show_format", str(path)])
    meta = json.loads(p.stdout or "{}")
    v = next((s for s in meta.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in meta.get("streams", []) if s.get("codec_type") == "audio"), None)
    return {
        "video_codec": v and v.get("codec_name"),
        "width": v and v.get("width"),
        "height": v and v.get("height"),
        "fps": v and v.get("r_frame_rate"),
        "duration_s": round(float(meta.get("format", {}).get("duration", 0)), 2) or None,
        "audio_codec": a and a.get("codec_name"),
    }


def scene_changes(path: str | Path, threshold: float = 0.30) -> int:
    p = _run(["ffmpeg", "-hide_banner", "-i", str(path),
              "-vf", f"select='gt(scene,{threshold})',metadata=print",
              "-an", "-f", "null", "-"])
    return len(re.findall(r"lavfi\.scene_score=", p.stderr))


def extract_frames(path: str | Path, times: list[float],
                   out_dir: str | Path | None = None) -> list[dict]:
    out = Path(out_dir or tempfile.mkdtemp(prefix="ak_frames_"))
    frames = []
    for t in times:
        f = out / f"frame_{t:05.1f}s.jpg"
        _run(["ffmpeg", "-y", "-ss", str(t), "-i", str(path),
              "-frames:v", "1", "-q:v", "3", str(f)], timeout=60)
        ok = f.exists() and f.stat().st_size > 5000
        if ok:  # re-decode to prove the JPEG is not a zero-byte accident
            chk = _run(["ffprobe", "-v", "quiet", "-print_format", "json",
                        "-show_streams", str(f)])
            ok = bool(json.loads(chk.stdout or "{}").get("streams"))
        frames.append({"t": t, "path": str(f), "bytes": f.stat().st_size if f.exists() else 0,
                       "decodes": ok})
    return frames


# ---------------------------------------------------------------- audio ----

def loudness(path: str | Path) -> dict:
    p = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
              "-af", "ebur128=peak=true", "-f", "null", "-"])
    lu = re.findall(r"I:\s*(-?[0-9.]+)\s*LUFS", p.stderr)
    tp = re.findall(r"Peak:\s*(-?[0-9.]+)\s*dBFS", p.stderr)
    return {"integrated_lufs": float(lu[-1]) if lu else None,
            "true_peak_dbfs": float(tp[-1]) if tp else None}


def silences(path: str | Path, noise_db: float = -35.0, min_d: float = 0.6) -> list[float]:
    p = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
              f"silencedetect=noise={noise_db}dB:d={min_d}", "-f", "null", "-"])
    return [round(float(s), 2) for s in re.findall(r"silence_start: ([0-9.]+)", p.stderr)]


# ---------------------------------------------------------------- music ----

def music_signature(path: str | Path, seconds: int = 30, sr: int = 22050) -> dict:
    """Heuristic music/speech discriminator from decoded PCM (no deps beyond numpy).
    Music: dense rhythmic onsets (>=1/s) + tonal spectra (flatness < 0.35)."""
    import numpy as np
    raw = _run(["ffmpeg", "-v", "quiet", "-i", str(path), "-t", str(seconds),
                "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"], binary=True)
    pcm = np.frombuffer(raw.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if len(pcm) < 2048:
        return {"verdict": "NO-AUDIO", "onsets_per_sec": 0.0, "spectral_flatness_mean": None,
                "rms": round(float(np.sqrt(np.mean(pcm ** 2))) if len(pcm) else 0.0, 5)}
    hop, win = 512, 1024
    fr = np.lib.stride_tricks.sliding_window_view(pcm, win)[::hop]
    spec = np.abs(np.fft.rfft(fr * np.hanning(win), axis=1))
    flux = np.maximum(0, np.diff(spec, axis=0)).sum(axis=1)
    onsets = int((flux[1:] > flux.mean() + 1.5 * flux.std()).sum())
    flat = np.exp(np.mean(np.log(spec + 1e-9), axis=1)) / (np.mean(spec, axis=1) + 1e-9)
    rms = float(np.sqrt(np.mean(pcm ** 2)))
    ops, sfm = onsets / (len(pcm) / sr), float(flat.mean())
    if rms < 1e-4:
        verdict = "SILENT"
    elif ops >= 1.0 and sfm < 0.35:
        verdict = "MUSIC-PRESENT"
    elif ops >= 1.0:
        verdict = "MIXED-SPEECH+MUSIC"
    else:
        verdict = "SPEECH-DOMINANT"
    return {"verdict": verdict, "onsets_per_sec": round(ops, 2),
            "spectral_flatness_mean": round(sfm, 4), "rms": round(rms, 5)}


def separate_stems(path: str | Path, out_dir: str | Path) -> dict | None:
    """Demucs vocal/instrumental split. Returns None when Demucs is not installed."""
    try:
        import demucs.api  # noqa: F401
    except ImportError:
        return None
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    import sys
    p = _run([sys.executable, "-m", "demucs", "-n", "htdemucs", "-o", str(out), str(path)],
             timeout=600)
    return {"ok": p.returncode == 0, "dir": str(out / "htdemucs" / Path(path).stem),
            "stderr_tail": p.stderr.strip().splitlines()[-3:] if p.stderr else []}


def transcribe(path: str | Path, model_size: str = "base") -> dict | None:
    """faster-whisper speech-to-text (word timestamps). None when not installed.
    Audio is decoded through ffmpeg to a 16 kHz mono array — bypasses PyAV
    (av>=15 dropped the metadata_errors kwarg faster-whisper expects)."""
    try:
        import numpy as np
        from faster_whisper import WhisperModel
    except ImportError:
        return None
    raw = _run(["ffmpeg", "-v", "quiet", "-i", str(path), "-ac", "1", "-ar", "16000",
                "-f", "s16le", "-"], binary=True)
    audio = np.frombuffer(raw.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    m = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, info = m.transcribe(audio, vad_filter=True)
    segs = [{"start": round(s.start, 2), "end": round(s.end, 2), "text": s.text.strip()}
            for s in segments]
    return {"language": info.language, "duration_s": round(info.duration, 2), "segments": segs}


# ---------------------------------------------------------------- bridge ----

def to_script_profile(name: str, keywords: list[str], measurements: dict,
                      label: str = "media-measured") -> dict:
    """Map measured media features -> allenkids_scripts.SCRIPTS profile dict.
    attention: scene motion drives scroll-stop; cta: clean broadcast loudness
    (-18..-9 LUFS) keeps the CTA audible on mute-scroll backs.
    """
    m = measurements.get("measurements", measurements)
    scenes = m.get("scene_changes", 0)
    frames_ok = all(f.get("decodes") for f in m.get("frames", [])) if m.get("frames") else True
    attention = min(0.95, 0.55 + 0.03 * scenes + (0.05 if frames_ok else 0.0))
    lufs = (m.get("audio") or {}).get("integrated_lufs")
    cta = 0.80 + (0.05 if lufs is not None and -18 <= lufs <= -9 else 0.0)
    return {"label": label, "keywords": list(keywords),
            "attention": round(attention, 3), "intent_match": 0.90, "cta": round(cta, 3)}


def measure(path: str | Path, frame_times: list[float] | None = None) -> dict:
    """One-shot measurement of any media file: specs + motion + loudness + music."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(str(path))
    meta = ffprobe_meta(path)
    out: dict = {"file": str(path), "specs": meta, "measurements": {}}
    m = out["measurements"]
    if meta["video_codec"]:
        m["scene_changes"] = scene_changes(path)
        m["frames"] = extract_frames(path, frame_times or [1.0, meta["duration_s"] / 2 or 5.0])
    if meta["audio_codec"]:
        m["audio"] = loudness(path)
        m["silences"] = silences(path)
        m["music"] = music_signature(path)
    return out
