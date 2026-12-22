"""CPU engines run in isolated processes; one clone model per active job."""
import contextlib
import json
import io
import os
import sys
import tempfile
from pathlib import Path
from .prompt_cache import PromptCache
from .resources import release_temporary_memory, is_memory_error
from .audio_files import checkpoint_audio
from .engine_progress import progress_to, report

LANGUAGES = {"pt-BR": "Portuguese", "en-US": "English"}

# Set before importing any model runtime, including Gradio's optional analytics.
os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
os.environ["DO_NOT_TRACK"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"

class QwenEngine:
    def __init__(self, request):
        from .engine_policy import MEMORY_GIB, MemoryUnavailable
        from .resources import memory_available
        self.dtype = request.get("dtype", "float32")
        needed = MEMORY_GIB.get((request["engine"], self.dtype))
        if needed is None:
            raise ValueError("Perfil de voz incompatível com CPU.")
        available = memory_available() / 1024**3
        if available < needed:
            raise MemoryUnavailable(needed, available)
        import torch
        startup = io.StringIO()
        with contextlib.redirect_stdout(startup):
            from qwen_tts import Qwen3TTSModel
        for line in startup.getvalue().splitlines():
            if line.strip() and line.strip() != "********" and "flash-attn is not installed" not in line:
                print(line, file=sys.stderr)
        torch.backends.nnpack.set_flags(False)
        torch.set_num_threads(max(1, int(os.getenv("SAL0_THREADS", "4"))))
        torch.set_num_interop_threads(1)
        self.model = Qwen3TTSModel.from_pretrained(
            request["model_path"], device_map="cpu", dtype=getattr(torch, self.dtype),
            attn_implementation="eager", local_files_only=True, low_cpu_mem_usage=True,
        )
        self.model.model.talker.generation_config.pad_token_id = self.model.model.config.talker_config.codec_eos_token_id
        print(f"CPU · atenção PyTorch eager · {self.dtype} · sem CUDA", file=sys.stderr)
        self.prompts = PromptCache(Path(request["output"]).parent / "clone-prompts", request["engine"], self.dtype, request.get("model_revision"))

    def generate(self, request):
        import torch
        import soundfile as sf
        from .generation_limits import qwen_capacity
        from qwen_tts.inference.qwen3_tts_model import VoiceClonePromptItem
        transcript = (request.get("reference_text") or "").strip()
        if not transcript:
            raise ValueError("A gravação precisa ser transcrita antes da clonagem. Confira a preparação da referência.")
        with torch.inference_mode(), torch.autocast(device_type="cpu", dtype=torch.bfloat16, enabled=self.dtype == "bfloat16"), qwen_capacity(self.model.model.talker):
            report("reference")
            prompt = self.prompts.get(request["reference"], transcript,
                                     lambda: self.model.create_voice_clone_prompt(
                                         ref_audio=request["reference"], ref_text=transcript, x_vector_only_mode=False),
                                     VoiceClonePromptItem, torch)
            report("generating")
            wavs, sr = self.model.generate_voice_clone(
                text=request["text"], language=LANGUAGES[request["language"]],
                voice_clone_prompt=prompt, non_streaming_mode=True, max_new_tokens=4096,
            )
        if not wavs or not len(wavs[0]):
            raise ValueError("O modelo não gerou áudio. Confira sua referência.")
        output = Path(request["output"])
        report("writing")
        temporary = output.with_name(output.stem + ".partial.wav")
        sf.write(temporary, wavs[0], sr)
        os.replace(temporary, output)
        if request.get("checkpoint"):
            checkpoint_audio(output)

def decode_audio(source, directory):
    from .asr_memory import decode_audio as decoder
    return decoder(source, directory)

def transcribe(request):
    from .asr_memory import DiskFeatures
    from faster_whisper import WhisperModel
    threads = max(1, int(os.getenv("SAL0_THREADS", "4")))
    root = Path(request.get("work_dir", Path(request["output"]).parent / "asr-work"))
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="whisper-", dir=root) as directory:
        report("reading")
        with decode_audio(request["source"], directory) as audio:
            report("loading")
            model = WhisperModel(request["model_path"], device="cpu", compute_type="int8",
                                 cpu_threads=threads, num_workers=1, local_files_only=True)
            features = DiskFeatures(model.feature_extractor, directory)
            model.feature_extractor = features
            segments = None
            try:
                duration = len(audio) / 16000
                report("transcribing", completed=0, total=duration, unit="seconds")
                segments, _ = model.transcribe(
                    audio, language=request["language"].split("-")[0],
                    beam_size=5, vad_filter=True, word_timestamps=True, condition_on_previous_text=False,
                )
                cues = []
                for segment in segments:
                    if segment.text.strip():
                        cues.append({"start_ms": round(segment.start*1000), "end_ms": round(segment.end*1000), "text": segment.text.strip()})
                    report("transcribing", completed=min(duration, segment.end), total=duration, unit="seconds")
                report("transcribing", completed=duration, total=duration, unit="seconds")
                report("writing")
                from .storage import atomic_json
                atomic_json(request["output"], cues)
            finally:
                segments = None
                model = None
                features.close()
    release_temporary_memory()

def reply(value, stream=None):
    stream = stream or sys.stdout
    stream.write(json.dumps(value, ensure_ascii=False) + "\n")
    stream.flush()

def error_reply(exc, request, retryable=False):
    from .engine_policy import MemoryUnavailable, MEMORY_GIB
    from .resources import memory_available, TextCapacityExceeded
    value = {"error": str(exc)}
    memory_error = isinstance(exc, MemoryUnavailable) or is_memory_error(exc)
    if memory_error:
        from .catalog import CATALOG
        dtype = request.get("dtype", CATALOG[request["engine"]].get("dtype", "float32"))
        value.update(kind="memory", required=getattr(exc, "required", MEMORY_GIB[(request["engine"], dtype)]), available=getattr(exc, "available", memory_available()/1024**3))
        if not getattr(exc, "allow_split", True):
            value["allow_split"] = False
    elif isinstance(exc, TextCapacityExceeded):
        value["kind"] = "text_capacity"
    elif retryable and isinstance(exc, (RuntimeError, InterruptedError, TimeoutError)):
        value["kind"] = "interrupted"
    reply(value)

def main():
    if os.getenv("SAL0_OFFLINE_INFERENCE") == "1":
        from .offline import restrict_network
        restrict_network()
    if sys.argv[1:] == ["--check-imports"]:
        # Exercise this exact module entry point in each isolated interpreter.
        # No request, backend initialization or model weights are needed.
        reply({"ok": True, "check": "imports"})
        return
    try:
        from onnxruntime import disable_telemetry_events
        disable_telemetry_events()
    except ImportError:
        pass
    serving = sys.argv[1] == "--serve"
    request = json.loads(Path(sys.argv[2] if serving else sys.argv[1]).read_text(encoding="utf-8"))
    # Retain the control stream before backend stdout is redirected to the log.
    stream = sys.stdout
    def send_progress(event):
        if request.get("progress_file"):
            from .storage import atomic_json
            atomic_json(request["progress_file"], event)
        else:
            reply({"event": "progress", **event}, stream=stream)
    with progress_to(send_progress):
        run_request(request, serving)


def run_request(request, serving):
    from .catalog import is_clone
    if is_clone(request["engine"]):
        try:
            report("loading")
            with contextlib.redirect_stdout(sys.stderr):
                if request["engine"] == "f5-br":
                    from .f5_engine import F5Engine
                    engine = F5Engine(request)
                elif request["engine"] == "moss-nano":
                    from .moss_engine import MossEngine
                    engine = MossEngine(request)
                elif request["engine"] == "kitten-2":
                    from .kitten_engine import KittenEngine
                    engine = KittenEngine(request)
                elif request["engine"] in {"pocket-pt", "pocket-6", "pocket-24"}:
                    from .pocket_engine import PocketEngine
                    engine = PocketEngine(request)
                elif request["engine"] == "drama3":
                    from .drama3_engine import Drama3Engine
                    engine = Drama3Engine(request)
                elif request["engine"] == "chatterbox-pt-br":
                    from .chatterbox_engine import ChatterboxEngine
                    engine = ChatterboxEngine(request)
                elif request["engine"] in {"omnivoice", "omnivoice-br"}:
                    from .omnivoice_engine import OmniVoiceEngine
                    engine = OmniVoiceEngine(request)
                elif request["engine"] == "voxcpm2":
                    from .voxcpm_engine import VoxCPMEngine
                    engine = VoxCPMEngine(request)
                else:
                    engine = QwenEngine(request)
        except Exception as exc:
            import traceback
            traceback.print_exc(file=sys.stderr)
            if not serving:
                raise
            error_reply(exc, request)
            return
        if not serving:
            engine.generate(request)
            return
        reply({"ready": True})
        for line in sys.stdin:
            try:
                item = json.loads(line)
                with contextlib.redirect_stdout(sys.stderr):
                    engine.generate(item)
                release_temporary_memory()
                reply({"ok": True})
            except Exception as exc:
                import traceback
                traceback.print_exc(file=sys.stderr)
                error_reply(exc, request, retryable=True)
                return
    elif request["engine"].startswith("whisper-") and not serving:
        transcribe(request)
    else:
        raise ValueError("Motor não implementado.")

if __name__ == "__main__":
    main()
