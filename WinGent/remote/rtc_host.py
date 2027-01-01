"""aiortc session manager for WinGent Remote Control (video, audio, data channels, input)."""

import asyncio
import secrets
import threading
import time
import traceback

from . import display, input_inj, media, system_ops, transfer


def _offer_has_audio(sdp):
    for line in str(sdp or "").splitlines():
        if line.startswith("m=audio"):
            return True
    return False


def _answer_video_codec(sdp):
    import re
    in_video = False
    names = []
    for line in str(sdp or "").splitlines():
        if line.startswith("m=video"):
            in_video = True
            continue
        if line.startswith("m="):
            in_video = False
        if in_video:
            m = re.match(r"a=rtpmap:\d+\s+([A-Za-z0-9]+)", line)
            if m:
                names.append(m.group(1).upper())
    for want in ("VP8", "VP9", "H264", "H265", "HEVC", "AV1"):
        if want in names:
            return want
    return names[0] if names else ""


class RTCSession:
    def __init__(self, session_id, owner, client_id, pc, video_track, audio_track, display_id, fps, data_saver):
        self.id = session_id
        self.owner = owner
        self.client_id = client_id
        self.pc = pc
        self.video = video_track
        self.audio = audio_track
        self.display_id = display_id
        self.fps = fps
        self.data_saver = data_saver
        self.created = time.time()
        self.input_channel = None
        self.mouse_channel = None
        self.input_stats = {}
        self.video_ready = False
        self.keyframe_requests = 0
        self.sas_requests = 0
        self.last_clipboard = None
        self.closed = False
        self.codec = ""


class SessionManager:
    """Owns the asyncio loop that drives aiortc peer connections."""

    def __init__(self):
        self._lock = threading.RLock()
        self.sessions = {}
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._run_loop, name="wingent-rtc-loop", daemon=True)
        self._thread.start()
        self._stop_evt = threading.Event()
        self._clip_thread = threading.Thread(target=self._clipboard_loop, name="wingent-remote-clip", daemon=True)
        self._clip_thread.start()
        self._loop_ready = threading.Event()
        self._loop.call_soon_threadsafe(self._loop_ready.set)

    def _run_loop(self):
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_forever()
        except Exception:
            traceback.print_exc()

    def _submit(self, coro, timeout=25):
        self._loop_ready.wait(2.0)
        return asyncio.run_coroutine_threadsafe(coro, self._loop).result(timeout=timeout)

    def _wire_channel(self, session, channel):
        label = getattr(channel, "label", "") or "input"
        if label == "mouse":
            session.mouse_channel = channel
        else:
            session.input_channel = channel

        @channel.on("message")
        def on_message(message):
            try:
                if isinstance(message, (bytes, bytearray, memoryview)):
                    input_inj.handle_wire(bytes(message), session.display_id, session.input_stats)
                elif isinstance(message, str):
                    if message == "sas":
                        session.sas_requests += 1
                        self._send_binary_now(session, bytes([0x14, 1 if system_ops.send_sas() else 0]))
                    elif message == "request-keyframe":
                        session.keyframe_requests += 1
                    elif message == "video-ready":
                        session.video_ready = True
            except Exception:
                traceback.print_exc()

        @channel.on("close")
        def on_close():
            try:
                input_inj.release_all()
            except Exception:
                pass

    def _send_binary_now(self, session, payload):
        channel = session.input_channel
        if channel is not None and getattr(channel, "readyState", "") == "open":
            try:
                channel.send(payload)
            except Exception:
                pass

    def _send_text_now(self, session, text):
        channel = session.input_channel
        if channel is not None and getattr(channel, "readyState", "") == "open":
            try:
                channel.send(text)
            except Exception:
                pass

    async def _create_offer(self, owner, body):
        from aiortc import RTCPeerConnection, RTCSessionDescription

        sdp = body.get("sdp")
        if not isinstance(sdp, str) or not sdp.strip():
            raise ValueError("Missing sdp")
        displays = display.list_displays()
        if not displays:
            raise ValueError("No display is available to capture")
        display_id = body.get("displayID", body.get("displayId"))
        if display_id is None or not any(d["id"] == str(display_id) for d in displays):
            display_id = (display.get_display() or displays[0])["id"]
        try:
            fps = int(body.get("fps") or 15)
        except (TypeError, ValueError):
            fps = 15
        fps = max(2, min(fps, 30))
        data_saver = bool(body.get("dataSaver", False))
        max_w = body.get("maxWidth")
        max_h = body.get("maxHeight")
        try:
            max_w = int(max_w) if max_w else None
            max_h = int(max_h) if max_h else None
        except (TypeError, ValueError):
            max_w = max_h = None
        if data_saver and not (max_w and max_h):
            max_w, max_h = 1280, 720
        video_track = media.DesktopVideoTrack(display_id, fps=fps, max_width=max_w, max_height=max_h, data_saver=data_saver)
        audio_track = None
        want_audio = bool(body.get("audio")) or _offer_has_audio(sdp)
        pc = RTCPeerConnection()
        session_id = secrets.token_hex(8)
        session = RTCSession(session_id, owner, str(body.get("clientId") or ""), pc, video_track,
                             None, display_id, fps, data_saver)
        if want_audio:
            audio_track = media.RemoteAudioTrack()
            session.audio = audio_track

        @pc.on("datachannel")
        def on_datachannel(channel):
            self._wire_channel(session, channel)

        @pc.on("connectionstatechange")
        def on_state():
            if pc.connectionState in ("failed", "closed"):
                video_track.stop()

        pc.addTrack(video_track)
        if audio_track is not None:
            pc.addTrack(audio_track)
        await pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        answer = await pc.createAnswer()
        await pc.setLocalDescription(answer)
        deadline = time.monotonic() + 2.0
        while pc.iceGatheringState != "complete" and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        answer_sdp = pc.localDescription.sdp if pc.localDescription else answer.sdp
        session.codec = _answer_video_codec(answer_sdp)
        with self._lock:
            displaced = []
            if session.client_id:
                for sid, other in list(self.sessions.items()):
                    if sid != session_id and other.client_id == session.client_id:
                        displaced.append(other)
            for other in displaced:
                self._send_text_now(other, "session-replaced")
                self.sessions.pop(other.id, None)
            self.sessions[session_id] = session
        for other in displaced:
            try:
                self._send_text_now(other, "session-replaced")
            except Exception:
                pass
        return session_id, answer_sdp

    def create_offer(self, owner, body):
        return self._submit(self._create_offer(owner, body), timeout=25)

    async def _close_pc(self, session):
        try:
            session.closed = True
            if session.video:
                session.video.stop()
            if session.audio:
                session.audio.stop()
            await session.pc.close()
        except Exception:
            pass

    async def _answer_audio(self, session, body):
        from aiortc import RTCSessionDescription
        sdp = body.get("sdp")
        if not isinstance(sdp, str):
            return {"ok": True}
        if session.audio is None:
            session.audio = media.RemoteAudioTrack()
            session.pc.addTrack(session.audio)
        await session.pc.setRemoteDescription(RTCSessionDescription(sdp=sdp, type="offer"))
        answer = await session.pc.createAnswer()
        await session.pc.setLocalDescription(answer)
        deadline = time.monotonic() + 2.0
        while session.pc.iceGatheringState != "complete" and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        return {"sdp": session.pc.localDescription.sdp if session.pc.localDescription else answer.sdp}

    def _get(self, session_id, owner=None):
        session = self.sessions.get(session_id)
        if session is None:
            return None
        if owner is not None and session.owner != owner:
            return None
        return session

    def has_session(self, session_id, owner=None):
        with self._lock:
            return self._get(session_id, owner) is not None

    def update_stream(self, session_id, owner, body):
        with self._lock:
            session = self._get(session_id, owner)
            if session is None:
                return None
        fps = body.get("fps")
        data_saver = body.get("dataSaver")
        max_w = body.get("maxWidth")
        max_h = body.get("maxHeight")
        with_sizes = bool(max_w and max_h)
        session.video.set_options(fps=fps, max_width=max_w if with_sizes else None,
                                  max_height=max_h if with_sizes else None, data_saver=data_saver)
        if fps:
            try:
                session.fps = max(2, min(int(fps), 30))
            except Exception:
                pass
        if data_saver is not None:
            session.data_saver = bool(data_saver)
        out = {}
        if with_sizes:
            out["maxSizeApplied"] = True
        return out

    def switch_display(self, session_id, owner, display_id, body=None):
        with self._lock:
            session = self._get(session_id, owner)
            if session is None:
                return False
        target = display.get_display(display_id)
        if target is None or str(target["id"]) != str(display_id):
            if not any(d["id"] == str(display_id) for d in display.list_displays()):
                return False
        body = body or {}
        session.video.set_options(fps=body.get("fps"), max_width=body.get("maxWidth") or None,
                                  max_height=body.get("maxHeight") or None,
                                  data_saver=body.get("dataSaver"), display_id=str(display_id))
        session.display_id = str(display_id)
        return True

    def answer_audio(self, session_id, owner, body):
        with self._lock:
            session = self._get(session_id, owner)
            if session is None:
                return None
        return self._submit(self._answer_audio(session, body), timeout=20)

    def stats(self, session_id, owner):
        with self._lock:
            session = self._get(session_id, owner)
            if session is None:
                return None
        video = session.video
        max_bps = media.estimated_bitrate(session.data_saver, video.width or 1920, video.height or 1080, video.fps)
        now = time.monotonic()
        elapsed = max(0.001, now - video.started)
        data = {
            "encoderImplementation": "aiortc-pyav",
            "powerEfficientEncoder": False,
            "framesEncoded": video.frames,
            "frameWidth": video.width,
            "frameHeight": video.height,
            "targetBitrate": max_bps,
            "maxBitrate": 12_000_000,
            "captureFps": video.fps,
            "hdr": False,
            "totalEncodeTime": round(elapsed, 2),
            "error": "",
            "dataSaver": bool(session.data_saver),
            "inputCounts": dict(session.input_stats),
            "videoReady": bool(session.video_ready),
            "keyframeRequests": session.keyframe_requests,
            "codec": session.codec or "VP8",
        }
        return data

    def delete(self, session_id, owner=None):
        with self._lock:
            session = self._get(session_id, owner)
            if session is None:
                return False
            self.sessions.pop(session_id, None)
        try:
            self._submit(self._close_pc(session), timeout=10)
        except Exception:
            pass
        try:
            input_inj.release_all()
        except Exception:
            pass
        return True

    def close_all(self):
        with self._lock:
            sessions = list(self.sessions.values())
            self.sessions.clear()
        for session in sessions:
            try:
                self._submit(self._close_pc(session), timeout=5)
            except Exception:
                pass

    def list_status(self):
        with self._lock:
            rows = []
            for s in self.sessions.values():
                try:
                    cs = s.pc.connectionState
                    ice = s.pc.iceConnectionState
                except Exception:
                    cs, ice = "unknown", "unknown"
                rows.append({
                    "id": s.id,
                    "direct": not str(s.owner).startswith("tailnet:"),
                    "connectionState": cs,
                    "iceState": ice,
                    "width": s.video.width,
                    "height": s.video.height,
                    "fps": s.fps,
                    "framesEncoded": s.video.frames,
                    "dataSaver": False,
                    "encoder": "aiortc-pyav",
                    "displayId": s.display_id,
                    "created": s.created,
                    "peer": "",
                    "connected": cs == "connected",
                    "inputCounts": dict(s.input_stats),
                    "videoReady": bool(s.video_ready),
                    "codec": s.codec,
                    "audioReady": bool(s.audio is not None),
                    "audioFrames": int(getattr(s.audio, "frames", 0) or 0),
                    "audioLoopback": bool(getattr(s.audio, "loopback_active", False)),
                })
            return rows

    def get_session_info(self, session_id):
        with self._lock:
            s = self.sessions.get(session_id)
            if not s:
                return None
            return {"id": s.id, "display": s.display_id, "connected": s.pc.connectionState == "connected",
                    "created": s.created, "peer": "", "owner": s.owner}

    def _clipboard_loop(self):
        # Poll the host clipboard and push text changes over open data channels (0x12).
        while not self._stop_evt.wait(0.9):
            try:
                text = transfer.get_text()
            except Exception:
                continue
            with self._lock:
                sessions = list(self.sessions.values())
            for session in sessions:
                if session.closed:
                    continue
                if session.last_clipboard is None:
                    session.last_clipboard = text
                    continue
                if text == session.last_clipboard:
                    continue
                session.last_clipboard = text
                try:
                    encoded = text.encode("utf-8")
                    if len(encoded) > 1_000_000:
                        continue
                    frame = bytes([0x12, 0]) + len(encoded).to_bytes(4, "little") + encoded
                    self._loop.call_soon_threadsafe(self._send_binary_now, session, frame)
                except Exception:
                    pass

    def shutdown(self):
        self._stop_evt.set()
        self.close_all()
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
        except Exception:
            pass
