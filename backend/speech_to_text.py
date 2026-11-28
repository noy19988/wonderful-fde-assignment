"""Turns a recorded question into text, so the analyst can ask by voice.

It runs OpenAI's open-source Whisper model locally (through the faster-whisper library):
no API key, nothing is sent to another service, and it understands many languages, Hebrew included.
The model (about 500 MB for "small") is downloaded once, the first time it is used.
"""

import functools
import io

import av
import numpy as np
from faster_whisper import WhisperModel

import config

SAMPLE_RATE = 16_000   # what Whisper expects: 16 kHz, mono


class AudioError(Exception):
    """The audio could not be read."""


@functools.cache
def _model() -> WhisperModel:
    return WhisperModel(config.SPEECH_TO_TEXT_MODEL, device="cpu", compute_type="int8")


def transcribe(audio_bytes: bytes) -> dict:
    """{"text": what was said, "language": detected language code, e.g. "en" or "he"}"""
    segments, info = _model().transcribe(_decode(audio_bytes), beam_size=1)
    return {"text": "".join(segment.text for segment in segments).strip(), "language": info.language}


def _decode(audio_bytes: bytes) -> np.ndarray:
    """Any common audio format (WAV, WebM, MP3...) -> 16 kHz mono samples between -1 and 1."""
    try:
        with av.open(io.BytesIO(audio_bytes)) as container:
            resampler = av.AudioResampler(format="s16", layout="mono", rate=SAMPLE_RATE)
            chunks = []
            for frame in container.decode(audio=0):
                chunks += [f.to_ndarray() for f in resampler.resample(frame)]
            chunks += [f.to_ndarray() for f in resampler.resample(None)]   # flush the last samples
    except (av.error.FFmpegError, ValueError) as error:
        raise AudioError(f"Could not read the audio: {error}")
    if not chunks:
        raise AudioError("The recording is empty.")
    return np.concatenate(chunks, axis=1).flatten().astype(np.float32) / 32768.0
