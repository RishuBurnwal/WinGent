"""Media tracks for the Remote WebRTC host: desktop video + silent/loopback Opus-friendly audio."""

import asyncio
import fractions
import time

from aiortc import AudioStreamTrack, VideoStreamTrack
from aiortc.mediastreams import MediaStreamError

from . import display, native

VIDEO_CLOCK = 90000
AUDIO_RATE = 48000
AUDIO_PACKET_SAMPLES = 960  # 20 ms


class DesktopVideoTrack(VideoStreamTrack):
    """Captures one Windows display and yields BGR video frames to aiortc."""

    kind = "video"

    def __init__(self, display_id=None, fps=15, max_width=None, max_height=None, data_saver=False):
        super().__init__()
        self.display_id = display_id
        self.requested_fps = int(fps or 15)
        self.fps = max(2, min(self.requested_fps, 30))
        self.max_width = int(max_width) if max_width else None
        self.max_height = int(max_height) if max_height else None
        self.data_saver = bool(data_saver)
        self.frames = 0
        self.width = 0
        self.height = 0
        self.started = time.monotonic()
        self._stopped = False
        self.last_frame_time = 0.0

    def set_options(self, fps=None, max_width=None, max_height=None, data_saver=None, display_id=None):
        if fps is not None:
            try:
                self.requested_fps = int(fps)
            except (TypeError, ValueError):
                pass
            self.fps = max(2, min(self.requested_fps, 30))
        if max_width is not None and max_height is not None:
            self.max_width = int(max_width) or self.max_width
            self.max_height = int(max_height) or self.max_height
        if data_saver is not None:
            self.data_saver = bool(data_saver)
        if display_id is not None:
            self.display_id = display_id

    async def recv(self):
        if self._stopped:
            raise MediaStreamError
        try:
            pts, time_base = await self.next_timestamp()
        except Exception:
            raise MediaStreamError
        frame_start = time.monotonic()
        try:
            bgr = await asyncio.to_thread(
                display.capture_bgr, self.display_id, self.max_width, self.max_height
            )
        except Exception:
            bgr = None
        if bgr is None:
            from av import VideoFrame
            import numpy as np
            bgr = np.zeros((720, 1280, 3), dtype=np.uint8)
        from av import VideoFrame
        frame = VideoFrame.from_ndarray(bgr, format="bgr24")
        frame.pts = pts
        frame.time_base = time_base
        self.height, self.width = bgr.shape[0], bgr.shape[1]
        self.frames += 1
        self.last_frame_time = time.time()
        interval = 1.0 / float(self.fps)
        elapsed = time.monotonic() - frame_start
        if elapsed < interval:
            await asyncio.sleep(interval - elapsed)
        return frame

    def stop(self):
        self._stopped = True
        try:
            super().stop()
        except Exception:
            pass


class RemoteAudioTrack(AudioStreamTrack):
    """48 kHz stereo track. Uses WASAPI loopback when soundcard is installed, else silence."""

    kind = "audio"

    def __init__(self, loopback=True):
        super().__init__()
        self._stopped = False
        self.frames = 0
        self.loopback_active = False
        self._source = None
        if loopback:
            try:
                import soundcard as sc  # optional
                spk = sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)
                self._source = spk.recorder(samplerate=AUDIO_RATE, channels=2)
                self._source.__enter__()
                self.loopback_active = True
            except Exception:
                self._source = None
                self.loopback_active = False

    async def recv(self):
        if self._stopped or self.readyState != "live":
            raise MediaStreamError
        now = time.monotonic()
        if not hasattr(self, "_start"):
            self._start = now
            self._timestamp = 0
        else:
            self._timestamp += AUDIO_PACKET_SAMPLES
        wait = self._start + (self._timestamp / AUDIO_RATE) - now
        if wait > 0:
            await asyncio.sleep(wait)
        import numpy as np
        from av import AudioFrame
        samples = np.zeros((2, AUDIO_PACKET_SAMPLES), dtype=np.int16)
        if self._source is not None:
            try:
                chunk = await asyncio.to_thread(self._source.record, numframes=AUDIO_PACKET_SAMPLES)
                arr = np.asarray(chunk, dtype=np.float32)
                if arr.ndim == 2 and arr.shape[0] == AUDIO_PACKET_SAMPLES:
                    arr = arr.T
                if arr.shape == (2, AUDIO_PACKET_SAMPLES):
                    samples = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
            except Exception:
                pass
        # aiortc's Opus encoder expects packed interleaved s16 stereo.
        packed = np.ascontiguousarray(samples.T).reshape(1, -1)
        frame = AudioFrame.from_ndarray(packed, format="s16", layout="stereo")
        frame.sample_rate = AUDIO_RATE
        frame.pts = self._timestamp
        frame.time_base = fractions.Fraction(1, AUDIO_RATE)
        self.frames += 1
        return frame

    def stop(self):
        self._stopped = True
        try:
            if self._source is not None:
                self._source.__exit__(None, None, None)
        except Exception:
            pass
        self._source = None
        try:
            super().stop()
        except Exception:
            pass


def estimated_bitrate(data_saver, width, height, fps, maximum_bps=12_000_000):
    try:
        return native.bitrate_limit(data_saver, width, height, fps, maximum_bps)
    except Exception:
        return 3_000_000 if data_saver else maximum_bps
