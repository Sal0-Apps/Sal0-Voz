"""Pinned CPU bundles. Keep identifiers distinct from historical job snapshots."""

MOSS = "moss-nano"
POCKET = "pocket-6"
KITTEN = "kitten-2"
BR = "omnivoice-br"
CPU_MODELS = {
    MOSS: {
        "name": "Dublagem · MOSS-TTS Nano", "runtime": "moss", "sample_rate": 48000,
        "repo": "OpenMOSS-Team/MOSS-TTS-Nano-100M-ONNX", "revision": "1a901c370ea95b087bb36ed0b6e227c51c9801ef",
        "files": ["browser_poc_manifest.json", "tts_browser_onnx_meta.json", "tokenizer.model",
                  "moss_tts_decode_step.onnx", "moss_tts_global_shared.data", "moss_tts_local_cached_step.onnx",
                  "moss_tts_local_decoder.onnx", "moss_tts_local_fixed_sampled_frame.onnx",
                  "moss_tts_local_shared.data", "moss_tts_prefill.onnx"],
        "companions": [{"repo": "OpenMOSS-Team/MOSS-Audio-Tokenizer-Nano-ONNX",
                        "revision": "ceff0d0749bfb3fa2d61149794ec6feef0d1e1ae",
                        "files": ["codec_browser_onnx_meta.json", "moss_audio_tokenizer_decode_full.onnx",
                                  "moss_audio_tokenizer_decode_shared.data", "moss_audio_tokenizer_decode_step.onnx",
                                  "moss_audio_tokenizer_encode.data", "moss_audio_tokenizer_encode.onnx"]}],
        "license": "Apache-2.0", "memory_gib": 2.5, "download_gib": 0.71, "reference_text": False,
        "reference_hz": 48000, "reference_seconds": 8, "dtype": "onnx",
        "notice": "Clonagem em CPU via ONNX, sem transcrição da voz. Usa até 8 segundos da referência. Saída mono a 48 kHz.",
    },
    POCKET: {
        "name": "Ultrarrápido · Pocket PT 6 camadas", "runtime": "omnivoice", "languages": ["pt-BR"],
        "repo": "kyutai/pocket-tts", "revision": "64d365c78d353ddeadadf12dd2a2baaeeb7ae602",
        "files": ["README.md", "languages/portuguese/model.safetensors", "languages/portuguese/tokenizer.json"],
        "license": "CC-BY-4.0", "memory_gib": 2.0, "download_gib": 0.20, "reference_text": False,
        "gated": True, "access_url": "https://huggingface.co/kyutai/pocket-tts",
        "notice": "Clonagem em português sem transcrição. Aceite os termos em huggingface.co/kyutai/pocket-tts e salve um token de leitura nos ajustes de modelos.",
    },
    KITTEN: {
        "name": "Expressividade · KittenTTS 2", "runtime": "kitten", "runtime_binary": "kitten/bin/kitten-tts",
        "repo": "KittenML/kitten-tts-2", "revision": "c93cb7c271baa51d9ae8204d5277988906f235a2",
        "files": ["config.json", "LICENSE.md", "lm/config.json", "lm/model-tl2-emb4.safetensors",
                  "speaker/LICENSE", "speaker/model.safetensors", "cpp/model-tq2_1.gguf", "cpp/default/decoder.pt"],
        "companions": [{"repo": "ResembleAI/chatterbox-turbo", "revision": "749d1c1a46eb10492095d68fbcf55691ccf137cd",
                        "files": ["s3gen_meanflow.safetensors"]}],
        "license": "KittenML LICENSE.md e speaker/LICENSE · S3Gen MIT", "memory_gib": 5.5,
        "download_gib": 2.92, "reference_text": True, "reference_seconds": 10, "style_control": True, "dtype": "tq2_1",
        "notice": "Motor C++ ternário com emoções e reações em teste. Prefira 6 a 10 segundos de fala limpa. Escreva números por extenso em português.",
    },
    BR: {
        "name": "Português brasileiro · OmniVoice BR-PT 1.5", "runtime": "omnivoice", "languages": ["pt-BR"],
        "repo": "edwixx/omnivoice-brpt-v15", "revision": "79d5c97d0666ff9ad2fc35e87299e47fd4f2e743",
        "files": ["README.md", "config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json", "chat_template.jinja"],
        "companions": [{"repo": "k2-fsa/OmniVoice", "revision": "3fc979d1cd72492cd679c5ac2611e0d7ac047ba1",
                        "files": ["audio_tokenizer/LICENSE", "audio_tokenizer/config.json",
                                  "audio_tokenizer/model.safetensors", "audio_tokenizer/preprocessor_config.json"]}],
        "license": "Ajuste experimental de edwixx · observe os termos do OmniVoice e do tokenizador",
        "memory_gib": 5.5, "download_gib": 3.05, "reference_text": True, "reference_seconds": 10,
        "notice": "Ajuste para PT-BR com 16 passos em CPU. Usa até 10 segundos da gravação. Pode ser mais lento que MOSS e Pocket.",
    },
}
for model in CPU_MODELS.values():
    model.update(kind="tts", clone=True, fixed_precision=True)
    model.setdefault("sample_rate", 24000)
    model.setdefault("dtype", "float32")
