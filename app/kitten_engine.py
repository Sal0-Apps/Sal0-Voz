"""KittenTTS 2 CPU. Prepare each speaker once, then run the native CLI offline."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import storage as s
from .audio_files import checkpoint_audio
from .audio_precision import pcm24
from .catalog import runtime_binary
from .engine_progress import report
from .quality_profiles import seed_for
from .resources import TextCapacityExceeded

TAGS = {"happy": "joyful", "sad": "sad", "angry": "angry", "afraid": "nervous",
        "surprised": "surprised", "calm": "contemplative", "excited": "excited",
        "affectionate": "tender", "serious": "stern", "neutral": "mundane"}


def prepare_voice(folder, reference, transcript, dest):
    """Runs in a separate process to release Torch and S3Gen before synthesis."""
    import torch
    from safetensors import safe_open
    from kitten_ref.speaker import SpeakerEncoder, load_speaker_head
    from kitten_ref import vocoder
    torch.set_num_threads(int(os.getenv("SAL0_THREADS", "3")))
    config = json.loads((folder / "config.json").read_text())
    hidden = json.loads((folder / "lm/config.json").read_text())["hidden_size"]
    weights = folder / "lm/model-tl2-emb4.safetensors"
    with safe_open(weights, framework="pt") as f:
        state = {key.removeprefix("fp/"): f.get_tensor(key) for key in f.keys() if key.startswith("fp/spk_proj.")}
    head = load_speaker_head(hidden, folder / "lm", "cpu", torch.bfloat16, state=state)
    speaker = SpeakerEncoder(folder / config["speaker_embedding"], device="cpu")
    # Resolve the pinned S3 asset locally, even on the first use of a voice.
    def resolve(repo_id, filename, **kwargs):
        if (repo_id, filename) != (vocoder.CHATTERBOX_REPO, vocoder.S3GEN_WEIGHTS):
            raise ValueError("Dependência inesperada na preparação do Kitten.")
        return str(folder / filename)
    vocoder.hf_hub_download = resolve
    codec = vocoder.S3Codec(device="cpu")
    with torch.inference_mode():
        vector = torch.from_numpy(speaker(reference)).reshape(1, -1).to(torch.bfloat16)
        cond = codec.reference_conditioning(reference)
        voice = {"speaker": head(vector).float().flatten().tolist(), "transcript": transcript,
                 "reference_tokens": codec.encode_reference(reference),
                 "prompt_token": cond["prompt_token"].long().tolist(),
                 "prompt_feat": cond["prompt_feat"].float().tolist(),
                 "embedding": cond["embedding"].float().tolist()}
    s.atomic_json(dest, {"Sal0": voice})


def environment(binary):
    torch_lib = Path(sys.prefix) / "lib" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "site-packages/torch/lib"
    return dict(os.environ, LD_LIBRARY_PATH=f"{binary.parent}:{torch_lib}")


def run_native(command, env):
    for attempt in range(2):
        result = subprocess.run(command, capture_output=True, env=env, text=True)
        if not result.returncode:
            return result
        if not result.stderr.rstrip().endswith(("kitten-tts: invalid logits", "kitten-tts: no valid logits")):
            raise ValueError("Falha no KittenTTS 2. " + result.stderr[-800:])
        if attempt == 0:
            # Skip only the LM reference prompt. The projected speaker vector
            # and the S3 decoder conditioning still come from the same voice.
            report("kitten_recovery")
            command = [*command, "--no-reference"]
    raise ValueError("O Kitten não conseguiu reproduzir a voz. Tente outra gravação de referência.")


class KittenEngine:
    def __init__(self, request):
        self.root = Path(request["model_path"]).resolve()
        self.binary = runtime_binary("kitten-2")
        self.config = json.loads((self.root / "config.json").read_text())
        self.config.pop("cpp", None)  # Local export layout allows a private voices.json.

    def generate(self, request):
        report("reference")
        ref = Path(request["reference"])
        transcript = request.get("reference_text", "").strip()
        if not transcript:
            raise ValueError("Transcreva a referência do Kitten antes de gerar a fala.")
        key = hashlib.sha256(json.dumps([s.digest(ref), transcript, request.get("model_revision")]).encode()).hexdigest()
        cache = s.DATA / "cache" / "kitten" / (key + ".json")
        output = Path(request["output"])
        with tempfile.TemporaryDirectory(dir=output.parent) as work:
            assets = Path(work)
            if not cache.is_file():
                prep = assets / "prepare.json"
                s.atomic_json(prep, [str(self.root), str(ref), transcript, str(cache)])
                result = subprocess.run([sys.executable, "-m", "app.kitten_engine", str(prep)],
                                        stdout=sys.stderr, stderr=subprocess.PIPE, text=True)
                if result.returncode:
                    raise ValueError("Falha ao preparar a voz no Kitten. " + result.stderr[-800:])
            s.atomic_json(assets / "config.json", self.config)
            (assets / "voices.json").symlink_to(cache.resolve())
            (assets / "decoder.pt").symlink_to(self.root / "cpp/default/decoder.pt")
            text = request["text"].strip()
            tag = TAGS.get(request.get("voice_style"))
            if tag and not request.get("reaction"):
                text = f"[{tag}] {text}"
            floating = assets / "audio.wav"
            command = [str(self.binary), "--offline", "--assets", str(assets), "--data", str(self.binary.parent / "data"),
                       "--model", str(self.root / "cpp/model-tq2_1.gguf"), "--voice", "Sal0", "--text", text,
                       "--output", str(floating), "--threads", os.getenv("SAL0_THREADS", "3"),
                       "--seed", str(seed_for(request, key) % 2147483647),
                       "--preset", "expressive" if tag or request.get("reaction") else "stable"]
            if request["language"] == "pt-BR":
                command.append("--no-normalize")
            report("generating")
            result = run_native(command, environment(self.binary))
            if any(not chunk["terminated"] for chunk in json.loads(result.stdout)["chunks"]):
                raise TextCapacityExceeded("O Kitten atingiu o limite de geração do trecho.")
            report("writing")
            pcm24(floating, assets / "final.wav", 24000)
            os.replace(assets / "final.wav", output)
            if request.get("checkpoint"):
                checkpoint_audio(output)


if __name__ == "__main__":
    root, reference, text, destination = json.loads(Path(sys.argv[1]).read_text())
    prepare_voice(Path(root), Path(reference), text, Path(destination))
