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
}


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


async def synthesize_dialogue(
    text: str,
    voice: str,
    provider: str,
    out_wav: Path,
    duration: float,
) -> tuple[Path, str]:
    out_wav.parent.mkdir(parents=True, exist_ok=True)

    if provider == "elevenlabs":
        el_key = key("ELEVENLABS_API_KEY")
        if el_key:
            voice_id = ELEVENLABS_VOICE_MAP.get(voice, settings.elevenlabs_voice_id)
            mp3_tmp = out_wav.with_suffix(".mp3")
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
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(mp3_tmp), "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(out_wav)],
                check=True,
                capture_output=True,
            )
            mp3_tmp.unlink(missing_ok=True)
            return out_wav, f"elevenlabs ({voice_id})"

    if provider == "local" and module_available("kokoro"):
        kokoro_voice = voice if not voice.startswith("elevenlabs_") else "af_heart"
        note_suffix = ""
        if kokoro_voice == "qwen3_clone":
            logger.warning("qwen3_clone is not yet implemented locally; falling back to Kokoro af_heart.")
            kokoro_voice = "af_heart"
            note_suffix = ", fallback from qwen3_clone"
        try:
            def _run_kokoro() -> Path:
                import torch  # type: ignore

                if not hasattr(torch.jit, "script"):
                    torch.jit.script = lambda obj, *a, **kw: obj  # type: ignore[attr-defined]
                from kokoro import KPipeline  # type: ignore
                import soundfile as sf  # type: ignore

                pipe = KPipeline(lang_code="a", repo_id="hexgrad/Kokoro-82M")
                chunks = [audio for _, _, audio in pipe(text, voice=kokoro_voice, speed=1.0)]
                merged = np.concatenate(chunks) if chunks else np.zeros(24000, dtype=np.float32)
                sf.write(str(out_wav), merged, 24000)
                return out_wav

            await asyncio.to_thread(_run_kokoro)
            return out_wav, f"kokoro-82m ({kokoro_voice}{note_suffix})"
        except Exception as exc:
            logger.warning("Kokoro TTS synthesis failed (%s); falling back to synthetic cadence WAV.", exc)

    _write_synthetic_speech_wav(text, out_wav, duration)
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

    if script:
        tts_wav = audio_work / "tts_dialogue.wav"
        _, tts_backend = await synthesize_dialogue(script, audio_cfg.voice, provider, tts_wav, duration)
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
