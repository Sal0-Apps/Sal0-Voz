"""Image runtime check: import packages/help only; never load model weights."""
import os
import json
import subprocess
from app.catalog import runtime, runtime_binary


def main():
    # A clone job may fail in the earlier ASR subprocess. Validate the shared
    # runner under every interpreter before checking individual backend packages.
    seen = set()
    for engine in ("whisper-large-v3-turbo", "moss-nano", "kitten-2", "omnivoice-br", "pocket-6"):
        executable = runtime(engine)
        if executable in seen:
            continue
        seen.add(executable)
        result = subprocess.run([executable, "-m", "app.engine_runner", "--check-imports"],
                                capture_output=True, text=True, check=False)
        if result.returncode:
            raise RuntimeError(f"O ambiente {engine} não consegue iniciar o executor:\n{result.stderr}")
        assert json.loads(result.stdout) == {"ok": True, "check": "imports"}, result.stdout
        print(f"Executor imports ({engine}): PASS (no weights)")
    subprocess.run([runtime("whisper-large-v3-turbo"), "-c",
                    "import psutil; from faster_whisper import WhisperModel; "
                    "from app.asr_memory import DiskFeatures; print('Whisper CPU imports: PASS (no weights)')"], check=True)
    subprocess.run([runtime("omnivoice"), "-c",
                    "import torch; from omnivoice import OmniVoice, VoiceClonePrompt; "
                    "assert torch.version.cuda is None; print('OmniVoice CPU imports: PASS')"], check=True)
    subprocess.run([runtime("pocket-pt"), "-c",
                    "import torch, yaml, soundfile; from pocket_tts import TTSModel; "
                    "from app.pocket_engine import PocketEngine; "
                    "assert torch.version.cuda is None; print('Pocket adapters: PASS (no weights)')"], check=True)
    subprocess.run([runtime("moss-nano"), "-c",
                    "import ort_cpu_runtime, sentencepiece, soundfile; from app.moss_engine import MossEngine"], check=True)
    subprocess.run([runtime("kitten-2"), "-c",
                    "from kitten_ref import vocoder, speaker; from app.kitten_engine import environment; "
                    "from app.catalog import runtime_binary; import subprocess; binary = runtime_binary('kitten-2'); "
                    "assert (binary.parent / 'data/en/tagger.fst').is_file(); "
                    "subprocess.run([str(binary), '--help'], env=environment(binary), check=True)"], check=True)
    subprocess.run([runtime("f5-br"), "-c",
                    "from f5_tts.model import CFM, DiT; from vocos import Vocos; "
                    "from app.f5_engine import F5Engine; from importlib.resources import files; "
                    "import yaml; cfg=yaml.safe_load(files('pocket_tts').joinpath('config/portuguese_24l.yaml').read_text()); "
                    "assert cfg['flow_lm']['transformer']['num_layers']==24; print('F5 and Pocket 24: PASS')"], check=True)
    print("MOSS ONNX and Kitten C++: PASS")


if __name__ == "__main__":
    main()
