"""MOSS Nano with the upstream ONNX CPU runtime, without PyTorch."""
import json
import os
from pathlib import Path
import time

from . import storage as s
from .audio_files import checkpoint_audio
from .engine_progress import report
from .quality_profiles import seed_for
from .resources import TextCapacityExceeded


class MossEngine:
    def __init__(self, request):
        import sentencepiece as sp
        import onnxruntime as ort
        from ort_cpu_runtime import OrtCpuRuntime

        class LocalRuntime(OrtCpuRuntime):
            def resolve_manifest_relative_path(self, relative_path):
                # Both validated bundles share one directory in Sal0.
                return self.model_dir / Path(relative_path).name

            def _session(self, path_value):
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = self.thread_count
                opts.inter_op_num_threads = 1
                opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
                opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
                return ort.InferenceSession(str(path_value), opts, providers=["CPUExecutionProvider"])

        folder = Path(request["model_path"])
        self.model = LocalRuntime(folder, thread_count=int(os.getenv("SAL0_THREADS", "3")),
                                  max_new_frames=400, sample_mode="fixed")
        self.tokenizer = sp.SentencePieceProcessor(model_file=str(folder / "tokenizer.model"))

    def reference(self, path, key):
        import numpy as np
        import soundfile as sf
        cache = s.DATA / "cache" / "moss" / (key + ".json")
        try:
            return json.loads(cache.read_text())["codes"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        audio, rate = sf.read(path, dtype="float32", always_2d=True)
        if rate != 48000 or not len(audio):
            raise ValueError("A referência do MOSS precisa ser preparada a 48 kHz.")
        wave = np.repeat(audio.mean(axis=1)[None, None, :], 2, axis=1)
        encoder = self.model.sessions["codec_encode"]
        codes, lengths = encoder.run(["audio_codes", "audio_code_lengths"], {
            "waveform": wave, "input_lengths": np.array([len(audio)], dtype=np.int32)})
        rows = codes[0, :int(lengths.reshape(-1)[0]), :16].tolist()
        if not rows:
            raise ValueError("Referência vazia no MOSS.")
        s.atomic_json(cache, {"codes": rows})
        return rows

    def generate(self, request):
        import numpy as np
        import soundfile as sf
        report("reference")
        reference = request["reference"]
        key = s.digest(reference) + "-" + str(request.get("model_revision"))
        codes = self.reference(reference, key)
        self.model.rng = np.random.default_rng(seed_for(request, key))
        ids = self.tokenizer.encode(request["text"].strip(), out_type=int)
        rows = self.model.build_voice_clone_request_rows(codes, ids)
        last = 0.0

        def progress(frames, step, frame):
            nonlocal last
            now = time.monotonic()
            if now - last >= 0.5:
                report("generating", generated_frames=len(frames), generated_seconds=len(frames)*0.08)
                last = now

        report("generating")
        frames = self.model.generate_audio_frames(rows, on_frame=progress)
        if len(frames) >= 400:
            raise TextCapacityExceeded("O MOSS atingiu o limite do trecho.")
        if not frames:
            raise ValueError("O MOSS não gerou fala. Confira o texto e a gravação.")
        report("decoding")
        channels, count = self.model.decode_full_audio(frames)
        if not count:
            raise ValueError("O MOSS não produziu áudio.")
        mono = np.mean(channels, axis=0)
        if not np.isfinite(mono).all():
            raise ValueError("Áudio inválido do MOSS.")
        report("writing")
        output = Path(request["output"])
        tmp = output.with_suffix(".partial.wav")
        sf.write(tmp, mono / max(1.0, float(np.abs(mono).max())/0.999), 48000, subtype="PCM_24")
        os.replace(tmp, output)
        if request.get("checkpoint"):
            checkpoint_audio(output)
