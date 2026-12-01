"""MP3 speech generation using Edge's online speech service."""
import asyncio
import threading

import edge_tts


_speech_lock = threading.Lock()

VOICES = {
    "ar-SA-ZariyahNeural": {"language": "ar", "label": "Zariyah · Arabic (Saudi) · Female"},
    "ar-SA-HamedNeural": {"language": "ar", "label": "Hamed · Arabic (Saudi) · Male"},
    "en-US-JennyNeural": {"language": "en", "label": "Jenny · English (US) · Female"},
    "en-US-GuyNeural": {"language": "en", "label": "Guy · English (US) · Male"},
}


def generate_speech(text, voice, rate, destination):
    async def save():
        last_error = None
        for attempt in range(3):
            try:
                speech = edge_tts.Communicate(
                    text, voice, rate=f"{rate:+d}%",
                    connect_timeout=20, receive_timeout=45, proxy="")
                await asyncio.wait_for(speech.save(str(destination)), timeout=90)
                return
            except Exception as exc:
                last_error = exc
                try:
                    destination.unlink(missing_ok=True)
                except OSError:
                    pass
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
        raise last_error

    # Edge's public speech endpoint is sensitive to concurrent handshakes.
    # Keep generation serialized across the UI and appointment worker.
    with _speech_lock:
        asyncio.run(save())
