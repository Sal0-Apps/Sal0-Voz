"""Brazilian F5-TTS and Vocos. Only verified local weights, no Hub lookups."""
import os
import time
from pathlib import Path
import unicodedata

from .audio_files import checkpoint_audio
from .engine_progress import report
from .quality_profiles import seed_for
from .resources import TextCapacityExceeded


class F5Engine:
    def __init__(self, request):
        import torch
        from f5_tts.model import CFM, DiT
        from safetensors.torch import load_file
        from vocos import Vocos
        from vocos.feature_extractors import MelSpectrogramFeatures
        from vocos.models import VocosBackbone
        from vocos.heads import ISTFTHead

        torch.set_num_threads(min(3, max(1, int(os.getenv("SAL0_THREADS", "3")))))
        torch.set_num_interop_threads(1)
        root = Path(request["model_path"])
        vocab = (root / "F5TTS_Base/vocab.txt").read_text().splitlines()
        self.model = CFM(transformer=DiT(
            dim=1024, depth=22, heads=16, ff_mult=2, text_dim=512, conv_layers=4,
            text_mask_padding=False, pe_attn_head=1, text_num_embeds=len(vocab), mel_dim=100,
        ), vocab_char_map={ch: i for i, ch in enumerate(vocab)})
        weights = load_file(root / "pt-br/model_last.safetensors", device="cpu")
        self.model.load_state_dict(weights, strict=True, assign=True)
        self.model.eval()
        # Instantiate the known architecture directly, without dynamic imports from a file.
        self.vocoder = Vocos(MelSpectrogramFeatures(sample_rate=24000, n_fft=1024, hop_length=256,
                                                   n_mels=100, padding="center"),
                             VocosBackbone(input_channels=100, dim=512, intermediate_dim=1536, num_layers=8),
                             ISTFTHead(dim=512, n_fft=1024, hop_length=256, padding="center"))
        self.vocoder.load_state_dict(torch.load(root / "pytorch_model.bin", map_location="cpu", weights_only=True))
        self.vocoder.eval()

    def generate(self, request):
        import torch
        import soundfile as sf
        if request["language"] != "pt-BR":
            raise ValueError("O F5 BR exige português brasileiro.")
        report("reference")
        source, rate = sf.read(request["reference"], dtype="float32")
        ref = unicodedata.normalize("NFC", request.get("reference_text", "").strip())
        if rate != 24000 or source.ndim != 1 or not ref:
            raise ValueError("O F5 precisa de uma referência mono a 24 kHz com transcrição.")
        audio = torch.from_numpy(source).unsqueeze(0)
        rms = audio.square().mean().sqrt().item()
        if rms < 1e-5:
            raise ValueError("A gravação de referência está silenciosa.")
        audio *= max(1, 0.1 / rms)
        text = unicodedata.normalize("NFC", request["text"].strip())
        ref += " " if ref.endswith((".", "?", "!")) else ". "
        frames = len(source) // 256
        # Estimate duration from the reference speaking rate, within a bounded range.
        per_byte = max(3.5, min(10, frames / len(ref.encode())))
        duration = frames + max(52, round(per_byte * len(text.encode())))
        if duration > 2200:
            raise TextCapacityExceeded("O trecho ultrapassa a janela de áudio do F5.")
        steps = 16
        done = 0
        started = time.monotonic()
        def advance(*args):
            nonlocal done
            done += 1
            report("sampling", completed=done, total=steps, unit="steps", elapsed_seconds=time.monotonic()-started)
        hook = self.model.transformer.register_forward_hook(advance)
        try:
            with torch.inference_mode():
                report("generating")
                sampled, _ = self.model.sample(cond=audio, text=[ref + text], duration=duration,
                                               steps=steps, cfg_strength=2, sway_sampling_coef=-1,
                                               seed=seed_for(request, ref))
                report("decoding")
                wave = self.vocoder.decode(sampled[:, frames:, :].transpose(1, 2)).squeeze(0)
                if not wave.numel() or not torch.isfinite(wave).all() or wave.abs().max() < 1e-6:
                    raise ValueError("O F5 não produziu áudio válido.")
                wave /= max(1, wave.abs().max().item() / 0.999)
        finally:
            hook.remove()
        report("writing")
        output = Path(request["output"])
        tmp = output.with_suffix(".partial.wav")
        sf.write(tmp, wave.numpy(), 24000, subtype="PCM_24")
        os.replace(tmp, output)
        if request.get("checkpoint"):
            checkpoint_audio(output)
