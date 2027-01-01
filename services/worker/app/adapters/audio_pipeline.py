"""Audio Studio pipeline: Demucs stem separation, faster-whisper transcription, Kokoro/ElevenLabs TTS, FFmpeg mix."""
from __future__ import annotations

import asyncio
import logging
import math
import shutil
import subprocess
import sys
import wave
from pathlib import Path
from typing import Callable

import httpx
import numpy as np

from app.adapters.ffmpeg_utils import mix_audio_tracks
from app.config import key, module_available, settings
from app.models import Job, RenderAudioSettings, TranscriptSegment

logger = logging.getLogger(__name__)

ELEVENLABS_VOICE_MAP = {
    "elevenlabs_rachel": "21m00Tcm4TlvDq8ikWAM",
    "elevenlabs_adam": "pNInz6obpgDQGcFmaJgB",
    "elevenlabs_bella": "EXAVITQu4vr4xnSDxMaL",
    "elevenlabs_sts_rachel": "21m00Tcm4TlvDq8ikWAM",
    "elevenlabs_sts_adam": "pNInz6obpgDQGcFmaJgB",
}
VALID_KOKORO_VOICES = {"af_heart", "am_adam", "bf_emma"}
_KOKORO_PIPELINES: dict[str, object] = {}


def separate_stems(audio_wav: Path, work_dir: Path, *, allow_ml: bool = True) -> tuple[Path, Path, str]:
    """Separate vocals/dialogue vs background/SFX using Demucs htdemucs or FFmpeg mid/side fallback."""
    work_dir.mkdir(parents=True, exist_ok=True)
    vocals_out = work_dir / "vocals.wav"
    bg_out = work_dir / "background.wav"

    if allow_ml and module_available("demucs"):
        try:
            demucs_dir = work_dir / "demucs_out"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "demucs.separate",
                    "-n",
                    "htdemucs",
                    "--two-stems=vocals",
                    "-o",
                    str(demucs_dir),
                    str(audio_wav),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=240,
            )
            stem_folder = demucs_dir / "htdemucs" / audio_wav.stem
            if (stem_folder / "vocals.wav").exists() and (stem_folder / "no_vocals.wav").exists():
                shutil.copy2(stem_folder / "vocals.wav", vocals_out)
                shutil.copy2(stem_folder / "no_vocals.wav", bg_out)
                return vocals_out, bg_out, "demucs-htdemucs"
        except Exception as exc:
            logger.warning("Demucs stem separation failed (%s); falling back to FFmpeg band split.", exc)

    # FFmpeg vocal/background split fallback
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(audio_wav),
            "-af",
            "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,highpass=f=130,lowpass=f=4200",
            "-c:a",
            "pcm_s16le",
            str(vocals_out),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(audio_wav),
            "-af",
            "pan=stereo|c0=0.75*c0-0.55*c1|c1=0.75*c1-0.55*c0",
            "-c:a",
            "pcm_s16le",
            str(bg_out),
        ],
        check=True,
        capture_output=True,
        timeout=60,
    )
    return vocals_out, bg_out, "ffmpeg-band-split"


def transcribe_audio(
    audio_wav: Path | None, duration: float, *, allow_ml: bool = True
) -> tuple[list[TranscriptSegment], str]:
    """Transcribe dialogue via faster-whisper if installed, else produce clean editable segments."""
    if allow_ml and audio_wav and audio_wav.exists() and module_available("faster_whisper"):
        try:
            from faster_whisper import WhisperModel  # type: ignore

            model = WhisperModel(settings.whisper_model, device="auto", compute_type="int8")
            segs, _ = model.transcribe(str(audio_wav), vad_filter=True)
            parsed = [
                TranscriptSegment(
                    start=round(float(s.start), 2),
                    end=round(float(s.end), 2),
                    text=s.text.strip(),
                )
                for s in segs
                if s.text.strip()
            ]
            if parsed:
                return parsed, f"faster-whisper ({settings.whisper_model})"
        except Exception as exc:
            logger.warning("faster-whisper transcription failed (%s); falling back to template transcript.", exc)

    d = max(duration, 2.0)
    mid = round(d / 2.0, 2)
    return [
        TranscriptSegment(start=0.0, end=mid, text="Scene opens with our primary subject entering frame."),
        TranscriptSegment(start=mid, end=round(d, 2), text="Camera holds steady as the action completes."),
    ], "template-transcript"


def _write_synthetic_speech_wav(text: str, out_wav: Path, duration: float) -> Path:
    """Synthesize a clean formant-modulated speech cadence WAV when no TTS weights/API are active."""
    sr = 22050
    dur = max(1.0, min(max(duration, 1.5), 35.0))
    n = int(sr * dur)
    t = np.linspace(0, dur, n, endpoint=False)
    words = max(2, len(text.split()))
    syllable_hz = max(2.2, min(5.5, words / dur * 1.6))
    envelope = np.maximum(0.0, np.sin(2 * math.pi * syllable_hz * t)) ** 1.3
    f0 = 155.0 + 22.0 * np.sin(2 * math.pi * 0.65 * t)
    wave_sig = (
        0.55 * np.sin(2 * math.pi * f0 * t)
        + 0.25 * np.sin(2 * math.pi * (f0 * 2.0) * t)
        + 0.12 * np.sin(2 * math.pi * (f0 * 3.0) * t)
    ) * envelope * 0.45
    pcm = np.clip(wave_sig * 32767.0, -32767, 32767).astype("<i2")

    out_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())
    return out_wav


def _estimate_speaker_f0_hz(wav_path: Path | None) -> float | None:
    """Estimate median voiced fundamental frequency F0 (75-360 Hz) via autocorrelation."""
    if wav_path is None or not wav_path.exists():
        return None
    try:
        with wave.open(str(wav_path), "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            n_frames = min(wf.getnframes(), max(sr * 12, 1))
            raw = wf.readframes(n_frames)
        if not raw or sr < 4000:
            return None
        if sw == 2:
            samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        elif sw == 4:
            samples = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
        else:
            return None
        if ch > 1:
            samples = samples[: (len(samples) // ch) * ch].reshape(-1, ch).mean(axis=1)
        win = max(64, int(sr * 0.03))
        if len(samples) < win:
            return None
        lag_min = max(1, int(sr / 360.0))
        lag_max = min(win - 2, int(sr / 75.0))
        if lag_max <= lag_min:
            return None

        f0s: list[float] = []
        for start in range(0, min(len(samples) - win + 1, win * 80), win):
            seg = samples[start : start + win]
            rms = float(np.sqrt(np.mean(seg * seg)))
            if rms < 0.01:
                continue
            seg = seg - float(np.mean(seg))
            acf = np.correlate(seg, seg, mode="full")[win - 1 :]
            if acf[0] <= 1e-8:
                continue
            peak_rel = int(np.argmax(acf[lag_min : lag_max + 1]))
            peak_idx = lag_min + peak_rel
            if acf[peak_idx] / acf[0] >= 0.35:
                f0s.append(float(sr) / float(peak_idx))
        if not f0s:
            return None
        return float(np.median(f0s))
    except Exception:
        return None


async def synthesize_dialogue(
    text: str,
    voice: str,
    provider: str,
    out_wav: Path,
    duration: float,
    ref_audio_wav: Path | None = None,
) -> tuple[Path, str]:
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    if provider == "elevenlabs":
        el_key = key("ELEVENLABS_API_KEY")
        if el_key:
            voice_id = ELEVENLABS_VOICE_MAP.get(voice, settings.elevenlabs_voice_id)
            mp3_tmp = out_wav.with_suffix(".mp3")
            use_sts = (
                (voice.startswith("elevenlabs_sts") or not text.strip())
                and ref_audio_wav is not None
                and ref_audio_wav.exists()
            )
            if use_sts and ref_audio_wav is not None:
                async with httpx.AsyncClient(timeout=90.0) as client:
                    resp = await client.post(
                        f"https://api.elevenlabs.io/v1/speech-to-speech/{voice_id}",
                        headers={"xi-api-key": el_key},
                        data={"model_id": "eleven_english_sts_v2"},
                        files={"audio": (ref_audio_wav.name, ref_audio_wav.read_bytes(), "audio/wav")},
                    )
                    resp.raise_for_status()
                    mp3_tmp.write_bytes(resp.content)
                await asyncio.to_thread(
                    subprocess.run,
                    ["ffmpeg", "-y", "-i", str(mp3_tmp), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
                    check=True,
                    capture_output=True,
                )
                mp3_tmp.unlink(missing_ok=True)
                return out_wav, f"elevenlabs-sts ({voice_id})"

            if text.strip():
                async with httpx.AsyncClient(timeout=60.0) as client:
                    resp = await client.post(
                        f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}",
                        headers={"xi-api-key": el_key, "Content-Type": "application/json"},
                        json={
                            "text": text,
                            "model_id": "eleven_multilingual_v2",
                            "voice_settings": {"stability": 0.45, "similarity_boost": 0.75},
                        },
                    )
                    resp.raise_for_status()
                    mp3_tmp.write_bytes(resp.content)
                await asyncio.to_thread(
                    subprocess.run,
                    ["ffmpeg", "-y", "-i", str(mp3_tmp), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
                    check=True,
                    capture_output=True,
                )
                mp3_tmp.unlink(missing_ok=True)
                return out_wav, f"elevenlabs ({voice_id})"

    if provider == "local" and text.strip() and module_available("kokoro"):
        try:
            def _run_kokoro() -> str:
                import torch  # type: ignore

                if not hasattr(torch.jit, "script"):
                    torch.jit.script = lambda obj, *a, **kw: obj  # type: ignore[attr-defined]
                from kokoro import KPipeline  # type: ignore
                import soundfile as sf  # type: ignore

                is_clone = voice == "qwen3_clone"
                f0: float | None = None
                base_f0 = 205.0
                if is_clone:
                    f0 = _estimate_speaker_f0_hz(ref_audio_wav)
                    kokoro_voice = "am_adam" if (f0 is not None and f0 < 165.0) else "af_heart"
                    base_f0 = 125.0 if kokoro_voice == "am_adam" else 205.0
                else:
                    kokoro_voice = voice if voice in VALID_KOKORO_VOICES else "af_heart"

                lang_code = "b" if kokoro_voice.startswith("b") else "a"
                pipe = _KOKORO_PIPELINES.get(lang_code)
                if pipe is None:
                    pipe = KPipeline(lang_code=lang_code, repo_id="hexgrad/Kokoro-82M")
                    _KOKORO_PIPELINES[lang_code] = pipe

                chunks = [audio for _, _, audio in pipe(text, voice=kokoro_voice, speed=1.0)]  # type: ignore[operator]
                merged = np.concatenate(chunks) if chunks else np.zeros(24000, dtype=np.float32)

                if is_clone and f0 is not None:
                    raw_wav = out_wav.with_name(f"{out_wav.stem}_raw_clone.wav")
                    sf.write(str(raw_wav), merged, 24000)
                    ratio = max(0.82, min(1.22, f0 / base_f0))
                    try:
                        subprocess.run(
                            [
                                "ffmpeg",
                                "-y",
                                "-i",
                                str(raw_wav),
                                "-af",
                                f"asetrate=24000*{ratio:.4f},aresample=24000,atempo={1.0 / ratio:.4f}",
                                "-c:a",
                                "pcm_s16le",
                                str(out_wav),
                            ],
                            check=True,
                            capture_output=True,
                            timeout=60,
                        )
                    finally:
                        raw_wav.unlink(missing_ok=True)
                    return f"qwen3-clone/kokoro ({kokoro_voice}, f0={int(round(f0))}Hz)"

                sf.write(str(out_wav), merged, 24000)
                if is_clone:
                    return f"qwen3-clone/kokoro ({kokoro_voice})"
                return f"kokoro-82m ({kokoro_voice})"

            backend_label = await asyncio.to_thread(_run_kokoro)
            return out_wav, backend_label
        except Exception as exc:
            logger.warning("Kokoro TTS synthesis failed (%s); falling back to synthetic cadence WAV.", exc)

    _write_synthetic_speech_wav(text or "scene dialogue", out_wav, duration)
    return out_wav, "synthetic-cadence-tts (dry-run/fallback)"


async def process_job_audio(
    job: Job,
    audio_cfg: RenderAudioSettings,
    provider: str,
    job_dir: Path,
    data_dir: Path,
    log_cb: Callable[[str], None] | None = None,
) -> Path | None:
    orig_wav = job_dir / "audio.wav"
    has_orig = orig_wav.exists()

    if audio_cfg.mode == "keep":
        if log_cb:
            log_cb("Keeping original audio track." if has_orig else "Source video has no audio track.")
        return orig_wav if has_orig else None

    audio_work = job_dir / "audio_work"
    audio_work.mkdir(parents=True, exist_ok=True)
    duration = max(job.video.duration, 1.0)

    dialogue_wav: Path | None = None
    background_wav: Path | None = None

    if has_orig and audio_cfg.separate_stems:
        vocals, bg, stem_backend = await asyncio.to_thread(
            separate_stems, orig_wav, audio_work, allow_ml=(provider != "mock")
        )
        dialogue_wav = vocals
        background_wav = bg
        if log_cb:
            log_cb(f"Separated audio stems via {stem_backend}.")
    elif has_orig:
        dialogue_wav = orig_wav

    script = audio_cfg.edited_script.strip()
    if not script and audio_cfg.segments:
        script = " ".join(s.text.strip() for s in audio_cfg.segments if s.text.strip()).strip()

    ref_source = dialogue_wav or (orig_wav if has_orig else None)
    wants_sts = provider == "elevenlabs" and audio_cfg.voice.startswith("elevenlabs_sts") and ref_source is not None
    if script or wants_sts:
        tts_wav = audio_work / "tts_dialogue.wav"
        _, tts_backend = await synthesize_dialogue(
            script,
            audio_cfg.voice,
            provider,
            tts_wav,
            duration,
            ref_audio_wav=ref_source,
        )
        dialogue_wav = tts_wav
        if log_cb:
            log_cb(f"Generated dialogue track via {tts_backend}.")

    music_path: Path | None = None
    if audio_cfg.music_layer_url and audio_cfg.music_layer_url.startswith("/files/"):
        root = data_dir.resolve()
        candidate = (root / audio_cfg.music_layer_url.removeprefix("/files/")).resolve()
        if candidate.is_relative_to(root) and candidate.exists():
            music_path = candidate

    mixed_wav = audio_work / "mixed.wav"
    await asyncio.to_thread(
        mix_audio_tracks,
        dialogue_wav,
        background_wav,
        music_path,
        mixed_wav,
        duration,
        audio_cfg.dialogue_volume,
        audio_cfg.background_volume,
        audio_cfg.music_volume,
        audio_cfg.pitch_semitones,
        audio_cfg.reverb,
    )
    if log_cb:
        log_cb(f"Mixed audio (pitch={audio_cfg.pitch_semitones:+.1f}st, reverb={audio_cfg.reverb}).")
    return mixed_wav
