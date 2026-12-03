"""Default output loopback only; no microphone and no background auto-start."""
import asyncio
import threading
import time
import wave


class Loopback:
    def __init__(self):
        self.stop = threading.Event()
        self.error = None
        self.device_changed = False
        self.ready = threading.Event()
        self.lock = threading.Lock()
        self.frames = bytearray()
        self.rate = self.channels = 0
        self.thread = threading.Thread(target=self._run, daemon=True, name='listen-loopback')

    def _run(self):
        try:
            import pyaudiowpatch as pa
            with pa.PyAudio() as p:
                device = p.get_default_wasapi_loopback()
                self.rate, self.channels = int(device['defaultSampleRate']), int(device['maxInputChannels'])
                stream = p.open(format=pa.paInt16, channels=self.channels, rate=self.rate,
                                input=True, input_device_index=device['index'], frames_per_buffer=1024)
                self.ready.set()
                last_check = time.monotonic()
                try:
                    while not self.stop.is_set():
                        data = stream.read(1024, exception_on_overflow=False)
                        with self.lock:
                            self.frames.extend(data)
                            # Hard bound: 24 seconds, never an unlimited capture queue.
                            limit = self.rate * self.channels * 2 * 24
                            if len(self.frames) > limit:
                                raise RuntimeError('audio backlog')
                        if time.monotonic() - last_check > 1:
                            if p.get_default_wasapi_loopback()['index'] != device['index']:
                                self.device_changed = True
                                raise RuntimeError('output device changed')
                            last_check = time.monotonic()
                finally:
                    stream.stop_stream()
                    stream.close()
        except Exception as error:
            self.error = type(error).__name__
            self.ready.set()

    async def start(self):
        self.thread.start()
        await asyncio.to_thread(self.ready.wait, 5)
        if not self.ready.is_set() or self.error:
            await self.close()
            raise RuntimeError('loopback unavailable')

    def drain(self, path):
        if self.error:
            raise RuntimeError('loopback lost')
        with self.lock:
            data = bytes(self.frames)
            self.frames.clear()
        if not data:
            raise RuntimeError('no audio captured')
        with wave.open(str(path), 'wb') as f:
            f.setnchannels(self.channels)
            f.setsampwidth(2)
            f.setframerate(self.rate)
            f.writeframes(data)

    async def close(self):
        self.stop.set()
        if self.thread.ident:
            await asyncio.to_thread(self.thread.join, 3)


def grab_frame(path, max_width=1280, return_probe=False):
    from PIL import ImageGrab
    image = ImageGrab.grab(all_screens=True).convert('RGB')
    image.thumbnail((max_width, max_width))
    image.save(path, 'JPEG', quality=75)
    if return_probe:
        import numpy as np
        return np.asarray(image.convert('L').resize((160, 90)), dtype=np.uint8)
