"""Single-process offline inference. NDJSON on stdin/stdout; never downloads."""
import contextlib
import csv
import json
import os
from pathlib import Path
import sys
import time

os.environ.update(OMP_NUM_THREADS='4', MKL_NUM_THREADS='4', HF_HUB_OFFLINE='1',
                  OPENBLAS_NUM_THREADS='4', NUMBA_NUM_THREADS='4', NUMEXPR_NUM_THREADS='4',
                  HF_HUB_DISABLE_TELEMETRY='1', HF_HUB_DISABLE_PROGRESS_BARS='1')
ROOT = Path(__file__).resolve().parents[2] / 'listen'
whisper = sound = None
whisper_variant = None
labels = []


def decode_audio(path, sampling_rate):
    # Decode directly through PyAV: v19 removed metadata_errors from av.open,
    # which faster-whisper 1.2.1's convenience decoder still passes.
    import av
    import numpy as np
    pieces = []
    count = 0
    resampler = av.AudioResampler(format='fltp', layout='mono', rate=sampling_rate)
    with av.open(str(path), mode='r') as container:
        for frame in container.decode(audio=0):
            for converted in resampler.resample(frame):
                samples = converted.to_ndarray().flatten()
                count += len(samples)
                if count > sampling_rate * 300:
                    raise ValueError('audio longer than five minutes')
                pieces.append(samples)
        for converted in resampler.resample(None):
            pieces.append(converted.to_ndarray().flatten())
    return np.concatenate(pieces) if pieces else np.zeros(0, dtype=np.float32)


def _default_hotwords() -> str:
    env_hw = (os.environ.get("LIVING_PET_HOTWORDS") or "").strip()
    if env_hw:
        return env_hw
    try:
        from data.plugins._pet_config import IDS
        return " ".join(IDS.wake_names) or IDS.bot_name
    except Exception:
        return "小宠"


def run(request):
    global whisper, whisper_variant, sound, labels
    op = request['op']
    if op == 'ping':
        return {'ready': True}
    # Only this plugin's temporary WAV files can be submitted to the worker.
    path = Path(request['path']).resolve()
    path.relative_to((ROOT / 'tmp').resolve())
    if op in ('asr', 'watch_asr', 'game_asr'):
        from faster_whisper import WhisperModel
        variant = 'small'
        if op == 'game_asr':
            variant = whisper_variant if whisper is not None else 'base'
        if whisper is not None and whisper_variant != variant:
            # The game and QQ/watch share the process and never keep two Whisper models.
            whisper.model.unload_model()
            whisper = None
        if whisper is None:
            model_root = ROOT if variant == 'small' else ROOT.parent / 'numen_chat'
            whisper = WhisperModel(str(model_root / f'models/whisper-{variant}'), device='cpu',
                                   compute_type='int8', cpu_threads=4, num_workers=1,
                                   local_files_only=True)
            whisper_variant = variant
        import numpy as np
        audio = decode_audio(path, 16000)
        if not len(audio) or np.max(np.abs(audio)) < .0001:
            return {'text': '', 'segments': [], 'accepted_segments': [], 'duration': len(audio) / 16000}
        is_watch = op == 'watch_asr'
        segments, info = whisper.transcribe(audio, language=None if is_watch else 'zh',
                                            beam_size=3 if op == 'game_asr' and variant == 'base' else 5,
                                            condition_on_previous_text=False,
                                            hotwords=None if is_watch else _default_hotwords(),
                                            vad_filter=True, vad_parameters={'min_silence_duration_ms': 500})
        rows = [{'start': s.start, 'end': s.end, 'text': s.text.strip(),
                 'avg_logprob': s.avg_logprob, 'no_speech_prob': s.no_speech_prob,
                 'compression_ratio': s.compression_ratio} for s in segments]
        # Reject suspected silence/hallucination, retain the raw scores in logs.
        accepted = [s for s in rows if s['no_speech_prob'] < .6 and
                    s['avg_logprob'] > -1.0 and s['compression_ratio'] < 2.4]
        return {'text': ' '.join(s['text'] for s in accepted), 'segments': rows, 'accepted_segments': accepted,
                'duration': info.duration, 'language': info.language,
                'language_probability': info.language_probability}
    if op == 'sound':
        import numpy as np
        import torch
        from cnn6 import Cnn6
        torch.set_num_threads(4)
        if sound is None:
            torch.set_num_interop_threads(1)
            sound = Cnn6()
            state = torch.load(ROOT / 'models/cnn6.pth', map_location='cpu', weights_only=True)
            sound.load_state_dict(state['model'], strict=True)
            sound.eval()
            with (ROOT / 'models/class_labels_indices.csv').open(encoding='utf8') as f:
                labels = [row['display_name'] for row in csv.DictReader(f)]
        audio = decode_audio(str(path), sampling_rate=32000)
        if not len(audio) or np.max(np.abs(audio)) < .0001:
            return {'events': [], 'silence': True}
        with torch.inference_mode():
            # Limit peak RAM; classify consecutive 5-second windows separately.
            windows = []
            for start in range(0, len(audio), 160000):
                chunk = audio[start:start + 160000]
                if len(chunk) < 32000:
                    chunk = np.pad(chunk, (0, 32000 - len(chunk)))
                scores = sound(torch.from_numpy(chunk).unsqueeze(0))[0].numpy()
                picks = scores.argsort()[-5:][::-1]
                windows.append({'start': start / 32000, 'events': [
                    {'label': labels[i], 'score': float(scores[i])} for i in picks if scores[i] >= .3]})
        return {'windows': windows, 'scores_are': 'model scores, not calibrated accuracy'}
    raise ValueError('unknown operation')


if __name__ == '__main__':
    for line in sys.stdin:
        started = time.monotonic()
        try:
            request = json.loads(line)
            with contextlib.redirect_stdout(sys.stderr):
                result = run(request)
            reply = {'ok': True, 'result': result}
        except Exception as error:
            # No raw exception/URL/config values on the IPC or application log.
            reply = {'ok': False, 'error': type(error).__name__}
        reply['elapsed'] = round(time.monotonic() - started, 3)
        print(json.dumps(reply, ensure_ascii=False), flush=True)
