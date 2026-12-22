FROM python:3.11-slim-bookworm AS torch-base
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/engines/kitten && /opt/engines/kitten/bin/pip install --no-cache-dir torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cpu

FROM torch-base AS native
RUN apt-get update && apt-get install -y --no-install-recommends build-essential cmake curl ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /src
ENV PATH=/opt/engines/kitten/bin:$PATH
RUN curl -fsSL --retry 3 https://codeload.github.com/KittenML/kitten-tts-2-cpp/tar.gz/2b9912e72245f5597c664d2be44a6e7ba0a3f293 | tar xz --strip-components=1 \
 && mkdir -p vendor/kitten-text-processing \
 && curl -fsSL --retry 3 https://codeload.github.com/KittenML/kitten-text-processing/tar.gz/1988d61ca82d51ad11cb4a541ac61e1f46677eb4 | tar xz --strip-components=1 -C vendor/kitten-text-processing
COPY scripts/build_kitten.sh /tmp/build_kitten.sh
RUN sh /tmp/build_kitten.sh /native/bin
RUN mkdir -p /sources/kitten_ref /sources/moss \
 && curl -fsSL --retry 3 https://codeload.github.com/KittenML/KittenTTS/tar.gz/7dbd28f8d5183a2c1657675977813c91fb6d2c0c | tar xz --strip-components=1 -C /sources \
 && cp /sources/kittenml/kittentts2/speaker*.py /sources/kittenml/kittentts2/vocoder.py /sources/kittenml/kittentts2/s3gen.py /sources/kitten_ref/ \
 && curl -fsSL --retry 3 https://codeload.github.com/OpenMOSS/MOSS-TTS-Nano/tar.gz/dc75ef90620157bc73cd2950614c79b4eba3ee01 | tar xz --strip-components=1 -C /sources/moss \
 && mkdir -p /native/licenses && cp LICENSE tools/kitten-tts/LICENSE-KITTENTTS /native/licenses/ \
 && cp vendor/kitten-text-processing/LICENSE /native/licenses/normalizer-LICENSE \
 && cp vendor/kitten-text-processing/NOTICE vendor/kitten-text-processing/LICENSE-SACREMOSES /native/licenses/ \
 && cp /sources/LICENSE /native/licenses/KittenML-LICENSE \
 && cp /sources/moss/LICENSE /native/licenses/MOSS-LICENSE

# Keep the expensive ggml kernels cached when changing sampler guards.
COPY scripts/guard_kitten.py /tmp/guard_kitten.py
RUN python /tmp/guard_kitten.py && cmake --build build --target kitten-tts --parallel 2 && cp build/bin/kitten-tts /native/bin/

FROM torch-base AS base
LABEL org.opencontainers.image.title="Sal0 Voz" org.opencontainers.image.source="https://github.com/Sal0-Apps/Sal0-Voz"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg espeak-ng libseccomp2 libsndfile1 libgomp1 sox gosu ca-certificates && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN python -m venv /opt/engines/whisper && /opt/engines/whisper/bin/pip install --no-cache-dir faster-whisper==1.1.1 requests==2.32.3
COPY requirements-kitten.txt .
RUN /opt/engines/kitten/bin/pip install --no-cache-dir -r requirements-kitten.txt
RUN python -m venv /opt/engines/moss && /opt/engines/moss/bin/pip install --no-cache-dir onnxruntime==1.23.2 sentencepiece==0.2.1 soundfile==0.14.0 numpy==2.2.6 psutil==7.0.0
RUN pip install --no-cache-dir huggingface-hub==0.36.0 && useradd --uid 1000 --create-home sal0
COPY requirements-omnivoice.txt ./
RUN python -m venv /opt/engines/omnivoice \
    && /opt/engines/omnivoice/bin/pip install --no-cache-dir torch==2.8.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cpu \
    && /opt/engines/omnivoice/bin/pip install --no-cache-dir -r requirements-omnivoice.txt

# The shared runner imports memory/process helpers inside the ASR venv too.
# Keep this small dependency layer after existing runtimes to reuse their cache.
RUN /opt/engines/whisper/bin/python -m pip install --no-cache-dir psutil==7.0.0
COPY requirements-pocket.txt ./
RUN /opt/engines/omnivoice/bin/python -m pip install --no-cache-dir -r requirements-pocket.txt
COPY requirements-f5.txt ./
# Avoid the training stack (wandb, datasets, etc.) in the shared inference environment.
RUN /opt/engines/omnivoice/bin/python -m pip install --no-cache-dir -r requirements-f5.txt \
    && /opt/engines/omnivoice/bin/python -m pip install --no-cache-dir --no-deps f5-tts==1.1.17 \
    && sed -i '/^from f5_tts.model.trainer/d;s/, "Trainer"//' /opt/engines/omnivoice/lib/python3.11/site-packages/f5_tts/model/__init__.py
COPY --from=native /native /opt/engines/kitten
COPY --from=native /sources/kitten_ref ./kitten_ref
COPY --from=native /sources/moss/ort_cpu_runtime.py ./ort_cpu_runtime.py
# Model weights are downloaded by the running app into the persistent /data volume.
# Keep runtime dependencies before app/version changes so updates reuse their layers.
COPY app ./app
COPY scripts ./scripts
COPY MANUAL.md README.md THIRD_PARTY_NOTICES.md ./
COPY licenses ./licenses
RUN chmod +x scripts/entrypoint.sh
ENV SAL0_OFFLINE_INFERENCE=1 SAL0_AUTO_DOWNLOAD_MODELS=1 SAL0_DATA=/data SAL0_THREADS=3 OMP_NUM_THREADS=3 MKL_NUM_THREADS=3 OPENBLAS_NUM_THREADS=3 HF_HOME=/data/models/hf HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 GRADIO_ANALYTICS_ENABLED=False DO_NOT_TRACK=1 PYANNOTE_METRICS_ENABLED=0 SAL0_ENGINES=/opt/engines
ENV OMP_WAIT_POLICY=PASSIVE KMP_BLOCKTIME=0 GOMP_SPINCOUNT=0 MALLOC_ARENA_MAX=2
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=10s --start-period=120s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:7860/health',timeout=5)"
ENTRYPOINT ["/app/scripts/entrypoint.sh"]
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--port","7860","--workers","1"]
LABEL org.opencontainers.image.version="0.7.0"
