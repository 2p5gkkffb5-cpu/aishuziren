from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class TTSResult:
    path: Path
    duration_ms: int
    provider: str
    error: str = ""


def synthesize_text(text: str, output_dir: Path, file_stem: str = "speech") -> TTSResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    output_path = output_dir / f"{safe_file_stem(file_stem)}.wav"
    clean_text = text.strip() or " "

    if os.getenv("TTS_PROVIDER", "").strip().lower() in {"gpt-sovits", "gptsovits"}:
        error = _try_gpt_sovits(clean_text, output_path)
        if not error and output_path.exists() and output_path.stat().st_size > 44:
            return TTSResult(output_path, read_wav_duration_ms(output_path), "gpt-sovits")

    error = _try_windows_sapi(clean_text, output_path)
    if not error and output_path.exists() and output_path.stat().st_size > 44:
        return TTSResult(output_path, read_wav_duration_ms(output_path), "windows-sapi")

    duration_ms = estimate_duration_ms(clean_text)
    write_silence_wav(output_path, duration_ms)
    return TTSResult(output_path, duration_ms, "silence-fallback", error=error)


def estimate_duration_ms(text: str) -> int:
    return max(2500, min(12000, len(text) * 180))


def read_wav_duration_ms(path: Path) -> int:
    with wave.open(str(path), "rb") as wav:
        frames = wav.getnframes()
        rate = wav.getframerate()
    if rate <= 0:
        return 0
    return int(frames * 1000 / rate)


def write_silence_wav(output_path: Path, duration_ms: int) -> None:
    sample_rate = 16000
    frames = int(sample_rate * duration_ms / 1000)
    with wave.open(str(output_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * frames)


def safe_file_stem(value: str) -> str:
    cleaned = "".join(char if char.isalnum() or char in {"_", "-"} else "_" for char in value.strip())
    return cleaned or "speech"


def _try_gpt_sovits(text: str, output_path: Path) -> str:
    base_url = os.getenv("GPT_SOVITS_API_URL", "http://127.0.0.1:9880").rstrip("/")
    ref_audio_path = os.getenv("GPT_SOVITS_REF_AUDIO_PATH", "").strip()
    prompt_text = os.getenv("GPT_SOVITS_PROMPT_TEXT", "").strip()
    text_lang = os.getenv("GPT_SOVITS_TEXT_LANG", "zh").strip() or "zh"
    prompt_lang = os.getenv("GPT_SOVITS_PROMPT_LANG", "zh").strip() or "zh"

    if not ref_audio_path:
        return "GPT_SOVITS_REF_AUDIO_PATH is required when TTS_PROVIDER=gpt-sovits"

    payload = {
        "text": text,
        "text_lang": text_lang,
        "ref_audio_path": ref_audio_path,
        "prompt_lang": prompt_lang,
        "prompt_text": prompt_text,
        "text_split_method": os.getenv("GPT_SOVITS_TEXT_SPLIT_METHOD", "cut5"),
        "batch_size": int(os.getenv("GPT_SOVITS_BATCH_SIZE", "1")),
        "media_type": "wav",
        "streaming_mode": 0,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{base_url}/tts",
        data=data,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(os.getenv("GPT_SOVITS_TIMEOUT_SECONDS", "120"))) as response:
            output_path.write_bytes(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        return f"GPT-SoVITS HTTP {error.code}: {detail}"
    except (OSError, TimeoutError, urllib.error.URLError) as error:
        return str(error)
    return ""


def _try_windows_sapi(text: str, output_path: Path) -> str:
    ps_path = output_path.with_suffix(".ps1")
    ps_path.write_text(
        "\n".join(
            [
                "Add-Type -AssemblyName System.Speech",
                "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                "$synth.Rate = 0",
                "$synth.Volume = 100",
                f"$synth.SetOutputToWaveFile('{powershell_quote(str(output_path))}')",
                f"$synth.Speak('{powershell_quote(text)}')",
                "$synth.Dispose()",
            ]
        ),
        encoding="utf-8-sig",
    )
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return str(error)
    if result.returncode != 0:
        return (result.stderr or result.stdout or "Windows SAPI TTS failed").strip()
    return ""


def powershell_quote(value: str) -> str:
    return value.replace("'", "''")
