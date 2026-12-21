import json
import hashlib
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import psutil
from . import storage as s
from .model_access import access_token
from .catalog import CATALOG, runtime, require, model_files, models_needed, DEFAULT_ASR_MODEL, is_clone, needs_reference_text
from .engine_session import EngineSession
from .engine_policy import choose_profile, MemoryUnavailable
from .engine_policy import MEMORY_GIB
from .resources import cgroup_memory, memory_available, release_temporary_memory, ProcessInterrupted, stop_process_tree, is_memory_error, TextCapacityExceeded
from .audio_files import audio_valid, checkpoint_audio
from .model_manager import manager as model_manager
from .media import ffargs, probe, input_args
from .script import subtitles, split_text
from .reactions import caption, synthesis_text, render_policy
from .omnivoice_quality import LEGACY_PROFILE, maximum_quality
from .quality_profiles import PROFILES, high_precision
from .cpu_models import CPU_MODELS
from .telegram import enqueue_job_notification

class Interrupted(Exception):
    pass

class Worker:
    def __init__(self):
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.lock = threading.RLock()
        self.thread = None
        self.clone_session = None
        self.active_job_id = None
        self.processing_engine = None
        self.progress_scope = (0, 0, "Preparando")
        self.telegram_progress = {}

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        for ident in s.job_ids("running"):
            self.update(ident, status="queued", stage="Retomando após reinício", retry_at=None)
        # Upgrade older RAM/interruption failures to the same automatic Resume.
        # A manual pause/cancel and invalid inputs remain under user control.
        for status in ("failed", "paused"):
            for ident in s.job_ids(status):
                saved = s.get("job", ident)
                if saved.get("retry_exhausted"):
                    continue
                detail = (str(saved.get("error") or "") + " " + str(saved.get("stage") or "")).lower()
                terms = ("out of memory", "defaultcpuallocator", "not enough memory", "std::bad_alloc",
                         "aguardando ram", "memória livre insuficiente", "memória do container próxima",
                         "pouca memória disponível", "modelo de voz foi interrompido",
                         "motor de voz encerrou a conexão", "o sistema encerrou o processo")
                if (is_memory_error(detail) or any(term in detail for term in terms)) and "instrução incompatível" not in detail and (status != "paused" or saved.get("stage") != "Pausado"):
                    self.update(ident, status="queued", stage="Retomando automaticamente dos trechos salvos", error=None, retry_at=None, consecutive_retries=0)
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=20)

    def update(self, ident, **fields):
        with self.lock:
            if "stage" in fields:
                fields.setdefault("progress_detail", None)
            job = s.get("job", ident)
            previous_status = job.get('status')
            job.update(fields)
            saved = s.put("job", job)
        event = None
        if saved.get('status') != previous_status:
            event = {'running':'started', 'queued':'paused'}.get(saved['status'], saved['status'])
        elif saved.get('status') == 'running' and 'progress' in fields:
            now, bucket = time.monotonic(), int(float(saved.get('progress') or 0)//10)
            last_bucket, last_time = self.telegram_progress.get(ident, (-1, 0))
            if bucket > last_bucket and now-last_time >= 60:
                self.telegram_progress[ident] = (bucket, now)
                event = 'progress'
        if event:
            enqueue_job_notification(saved, event)
        return saved

    def begin_progress(self, ident, start, span, label):
        self.progress_scope = (start, span, label)
        self.update(ident, progress=round(start, 1), stage=label)

    def engine_progress(self, ident, event):
        """Persist measured activity; phase weights make the overall % an estimate."""
        phases = {"kitten_recovery": "Recuperando a fala com o perfil da mesma voz",
                  "loading": "Carregando o modelo na CPU", "reading": "Lendo o áudio",
                  "reference": "Preparando a voz de referência", "generating": "Gerando a fala",
                  "sampling": "Calculando a fala", "decoding": "Convertendo a fala em áudio",
                  "writing": "Salvando o resultado", "transcribing": "Transcrevendo o áudio"}
        phase = event.get("phase")
        if phase not in phases:
            return
        with self.lock:
            job = s.get("job", ident)
            if job["status"] != "running":
                return
            start, span, label = self.progress_scope
            now = time.time()
            previous = job.get("progress_detail") or {}
            same = previous.get("phase") == phase and previous.get("chunk") == event.get("chunk")
            detail = {"phase": phase, "started": previous.get("started", now) if same else now,
                      "updated": now, "chunk": event.get("chunk")}
            generated = event.get("generated_seconds")
            if isinstance(generated, (int, float)) and math.isfinite(generated) and generated >= 0:
                detail["generated_seconds"] = generated
                frames = event.get("generated_frames")
                if isinstance(frames, int) and frames >= 0:
                    detail["generated_frames"] = frames
            message = phases[phase]
            fraction = {"decoding": 0.94, "writing": 0.98}.get(phase)
            completed, total = event.get("completed"), event.get("total")
            if (isinstance(completed, (int, float)) and isinstance(total, (int, float))
                    and math.isfinite(completed) and math.isfinite(total) and total > 0 and 0 <= completed <= total):
                detail.update(completed=completed, total=total, unit=event.get("unit"))
                if phase == "sampling" and event.get("unit") == "steps":
                    step = min(int(completed)+1, int(total))
                    message = f"Calculando passo {step} de {int(total)}" if completed < total else "Passos concluídos; preparando o áudio"
                    if event.get("chunk", 1) > 1:
                        message += f" · parte interna {event['chunk']}"
                    measured = event.get("fraction", completed/total)
                    if isinstance(measured, (int, float)) and math.isfinite(measured):
                        fraction = 0.94 * max(0, min(1, measured))
                    elapsed = event.get("elapsed_seconds")
                    if isinstance(elapsed, (int, float)) and math.isfinite(elapsed) and elapsed > 0 and 2 <= completed < total:
                        detail["eta_seconds"] = round(elapsed/completed*(total-completed))
                elif phase == "transcribing":
                    fraction = 0.98 * completed/total
            fields = {"stage": label + " · " + message, "progress_detail": detail}
            if fraction is not None:
                fields["progress"] = round(min(99, start + span*fraction), 1)
            self.update(ident, **fields)

    def check(self, ident):
        if self.stop_event.is_set():
            raise Interrupted()
        state = s.job_state(ident)
        if state["status"] != "running":
            raise Interrupted()
        if time.monotonic() - getattr(self, "metric_time", float("inf")) >= 2:
            self.metric_time = time.monotonic()
            try:
                parent = psutil.Process()
                used = sum(p.memory_info().rss for p in [parent, *parent.children(recursive=True)])
                self.peak_memory = max(self.peak_memory, used)
                self.update(ident, ram_mb=round(used/1024**2), peak_ram_mb=round(self.peak_memory/1024**2))
            except psutil.Error:
                pass
        minimum = int(os.getenv("SAL0_MIN_FREE_MB", "512")) * 1024**2
        if shutil.disk_usage(s.DATA).free < minimum:
            self.update(ident, status="paused", stage="Libere espaço em disco e retome")
            raise Interrupted()
        memory = psutil.virtual_memory()
        usage = cgroup_memory(Path("/sys/fs/cgroup"))
        if usage and usage[1] > usage[0]*0.94:
            cloning = state["mode"] != "asr" and not (self.processing_engine or "").startswith("whisper-")
            needed = MEMORY_GIB.get((state["engine"], state["dtype"]), 0.5) if cloning else 0.5
            raise MemoryUnavailable(needed, max(0, usage[0]-usage[1])/1024**3)
        if memory.available < 256*1024**2:
            raise MemoryUnavailable(0.5, memory.available/1024**3)

    def run(self, ident, args, cwd=None, progress_file=None):
        self.check(ident)
        log = s.DATA / "jobs" / ident / "process.log"
        env = os.environ.copy()
        env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1", PYANNOTE_METRICS_ENABLED="0", GRADIO_ANALYTICS_ENABLED="False", DO_NOT_TRACK="1")
        with log.open("ab") as output:
            log_start = log.stat().st_size
            process = subprocess.Popen(args, cwd=cwd, env=env, stdout=output, stderr=output, start_new_session=os.name == "posix")
            stamp = None
            def read_progress():
                nonlocal stamp
                if progress_file is None:
                    return
                try:
                    current = progress_file.stat().st_mtime_ns
                    if current != stamp:
                        event = json.loads(progress_file.read_text(encoding="utf-8"))
                        if isinstance(event, dict):
                            self.engine_progress(ident, event)
                        stamp = current
                except (OSError, ValueError):
                    pass
            try:
                while process.poll() is None:
                    self.check(ident)
                    read_progress()
                    self.stop_event.wait(0.4)
                read_progress()
                if process.returncode:
                    with log.open("rb") as stream:
                        stream.seek(max(log_start, log.stat().st_size - 4000))
                        detail = stream.read().decode("utf-8", errors="replace").strip()
                    reason = {-9: "O sistema encerrou o processo; verifique memória e limites do container.",
                              -4: "O motor encontrou uma instrução incompatível com esta CPU."}.get(process.returncode, "O motor não conseguiu concluir o processamento.")
                    if is_memory_error(detail):
                        state = s.job_state(ident)
                        needed = MEMORY_GIB.get((state["engine"], state["dtype"]), 0.5) if is_clone(self.processing_engine) else 0.5
                        raise MemoryUnavailable(needed, memory_available()/1024**3)
                    if process.returncode < 0 and process.returncode != -4:
                        raise ProcessInterrupted(f"{reason} Código {process.returncode}. {detail[-1200:]}")
                    raise ValueError(f"{reason} Código {process.returncode}. {detail[-1200:]}")
            finally:
                stop_process_tree(process)

    @staticmethod
    def speech_started(project, folder):
        return any(folder.glob("raw-*.parts.json")) or any(segment.get("pause_ms") is None and (not segment.get("reaction") or
                   (folder / f"render-{index:06d}.json").is_file()) and
                   any((folder / f"{prefix}-{index:06d}.json").is_file() for prefix in ("segment", "raw"))
                   for index, segment in enumerate(project.get("segments", [])))

    def close_clone(self):
        session, self.clone_session = self.clone_session, None
        if session:
            session.close()
            release_temporary_memory()

    def retry(self, ident, exc, project=None, waiting_memory=None):
        """Automatic equivalent of Resume, respecting manual pause/cancel."""
        self.close_clone()
        release_temporary_memory()
        with self.lock:
            job = s.get("job", ident)
            if job["status"] != "running":
                return
            project = project or job["snapshot"]
            folder = s.DATA / "jobs" / ident
            saved = sum(any((folder / f"{prefix}-{index:06d}.json").is_file() for prefix in ("segment", "raw"))
                        for index in range(len(project.get("segments", []))))
            saved += len(list(folder.glob("raw-*.part-*.json")))
            previous = job.get("consecutive_retries", 0) if saved <= job.get("retry_checkpoint_count", -1) else 0
            consecutive = previous + 1
            if consecutive > 3:
                self.update(ident, status="failed", stage="Três retomadas sem avanço. Revise o erro antes de retomar.",
                            error=str(exc)[-2000:], retry_at=None, retry_exhausted=True,
                            waiting_memory=waiting_memory, snapshot=project)
                return
            delay = min(300, 5 * 2**min(consecutive-1, 6))
            stage = f"Retomada automática em {delay}s · {saved} trechos salvos"
            if waiting_memory:
                stage = "Liberando RAM. " + stage
            self.update(ident, status="queued", snapshot=project, stage=stage, error=None,
                        waiting_memory=waiting_memory, retry_at=time.time()+delay,
                        automatic_retries=job.get("automatic_retries", 0)+1,
                        consecutive_retries=consecutive, retry_checkpoint_count=saved,
                        last_recovery_error=str(exc)[-2000:])

    def loop(self):
        while not self.stop_event.is_set():
            self.wake.clear()
            if self.stop_event.is_set():
                break
            with self.lock:
                job = None
                pending_ids = s.job_ids("queued")
                for candidate_id in pending_ids:
                    candidate = s.get("job", candidate_id)
                    if candidate.get("retry_at") and candidate["retry_at"] > time.time():
                        continue
                    try:
                        project = candidate["snapshot"]
                        if project.get("mode") not in {"asr", "tts", "dub"}:
                            raise ValueError("Projeto incompleto na fila.")
                        folder = s.DATA / "jobs" / candidate["id"]
                        locked = self.speech_started(project, folder)
                        profile = choose_profile(project, locked=locked)
                        if profile:
                            project.setdefault("requested_engine", project["engine"])
                            project.update(engine=profile["engine"], dtype=profile["dtype"])
                            if candidate.get("profile") != profile or candidate.get("waiting_memory"):
                                self.update(candidate["id"], snapshot=project, profile=profile, waiting_memory=None, memory_since=None)
                        needed = models_needed(project)
                        waiting = []
                        models = {}
                        for engine in needed:
                            try:
                                models[engine] = require(engine, "asr" if engine.startswith("whisper-") else "tts")
                            except ValueError:
                                if engine == "diagnostic":
                                    raise
                                if engine in {"qwen-1.7b", "qwen-0.6b", "voxcpm2", "drama3", "chatterbox-pt-br"}:
                                    raise ValueError("Perfil antigo indisponível. Abra o projeto e escolha um dos novos modelos.")
                                if engine in CPU_MODELS and CATALOG[engine].get("gated") and not access_token():
                                    raise ValueError("Autorize o Pocket nos ajustes de modelos e retome o trabalho.")
                                download = model_manager.status(engine) or {}
                                if download.get("status") == "completed" and model_files(engine)[0] is not None:
                                    raise ValueError("Os arquivos chegaram, mas o ambiente do modelo não está pronto. Atualize a imagem do aplicativo.")
                                if download.get("status") not in {"queued", "downloading", "failed", "cancelled"}:
                                    model_manager.request(engine, accept_license=True, automatic=True)
                                waiting.append(engine)
                        if waiting:
                            stage = "Preparando os modelos; seu trabalho começará automaticamente"
                            if any((model_manager.status(x) or {}).get("status") in {"failed", "cancelled"} for x in waiting):
                                stage = "Aguardando o modelo. Use Retomar preparação para continuar este trabalho."
                            old = s.get("job", candidate["id"])
                            if old.get("stage") != stage or old.get("waiting_models") != waiting:
                                self.update(candidate["id"], stage=stage, waiting_models=waiting)
                            continue
                        if needed:
                            project["model"] = models[needed[0]]
                        self.update(candidate["id"], snapshot=project)
                        job = candidate
                        break
                    except MemoryUnavailable as exc:
                        since = candidate.get("memory_since") or time.time()
                        if time.time() - since >= 180:
                            self.update(candidate["id"], status="paused", stage="Memória insuficiente por 3 minutos. Libere RAM e retome.",
                                        error=str(exc), retry_exhausted=True, retry_at=None)
                        else:
                            self.update(candidate["id"], stage=str(exc), memory_since=since, retry_at=time.time()+10,
                                        waiting_memory={"required_gib": exc.required, "available_gib": round(exc.available, 1)})
                    except Exception as exc:
                        self.update(candidate["id"], status="failed", stage="Não foi possível preparar este trabalho: " + str(exc), error=str(exc))
                if job:
                    self.update(job["id"], status="running", stage="Preparando", waiting_models=[], retry_at=None, started=time.time())
                    self.active_job_id = job["id"]
            if not job:
                self.wake.wait(2 if pending_ids else None)
                continue
            ident = job["id"]
            started = time.monotonic()
            self.peak_memory = 0
            self.metric_time = 0
            self.generated_audio = 0
            self.synthesis_time = 0
            try:
                self.execute(job)
                with self.lock:
                    self.check(ident)
                    finished = self.update(ident, status="completed", stage="Concluído — revise o resultado", progress=100, consecutive_retries=0, retry_at=None, waiting_memory=None, elapsed_seconds=round(time.monotonic()-started, 2))
            except Interrupted:
                if self.stop_event.is_set() and s.get("job", ident)["status"] == "running":
                    self.update(ident, status="queued", stage="Interrompido com segurança; aguardando reinício")
            except MemoryUnavailable as exc:
                project = s.get("job", ident)["snapshot"]
                folder = s.DATA / "jobs" / ident
                locked = self.speech_started(project, folder)
                if not locked and exc.required == MEMORY_GIB.get((project.get("engine"), project.get("dtype", "float32"))) and project.get("adaptive_memory", True):
                    failed = project.setdefault("memory_failed_profiles", [])
                    key = project["engine"] + "/" + project.get("dtype", "float32")
                    if key not in failed:
                        failed.append(key)
                self.retry(ident, exc, project, {"required_gib": exc.required, "available_gib": round(exc.available, 1)})
            except ProcessInterrupted as exc:
                self.retry(ident, exc)
            except TextCapacityExceeded as exc:
                self.retry(ident, exc)
            except Exception as exc:
                failed = self.update(ident, status="failed", stage=str(exc), error=str(exc))
            finally:
                with self.lock:
                    self.active_job_id = None
                    self.telegram_progress.pop(ident, None)
                self.close_clone()
                release_temporary_memory()

    def engine(self, ident, request, folder):
        previous, self.processing_engine = self.processing_engine, request["engine"]
        try:
            return self._engine(ident, request, folder)
        finally:
            self.processing_engine = previous

    def _engine(self, ident, request, folder):
        progress_file = None
        if request["engine"].startswith("whisper-"):
            self.close_clone()
            request["work_dir"] = str(folder / "asr-work")
            progress_file = folder / "engine-progress.json"
            progress_file.unlink(missing_ok=True)
            request["progress_file"] = str(progress_file)
        if is_clone(request["engine"]):
            project = s.get("job", ident)["snapshot"]
            request["dtype"] = project.get("dtype", CATALOG[request["engine"]].get("dtype", "float32"))
            if request["engine"] == "omnivoice":
                request["omnivoice_profile"] = project.get("omnivoice_profile", LEGACY_PROFILE)
                request["omnivoice_seed"] = project.get("omnivoice_seed")
            if request["engine"] in PROFILES:
                request["quality_profile"] = project.get("quality_profile", PROFILES[request["engine"]])
                request["model_seed"] = project.get("model_seed", 0)
        path = folder / "request.json"
        model, manifest, _ = model_files(request["engine"])
        request["model_path"] = str(model or (s.DATA / "models" / request["engine"]))
        request["model_revision"] = manifest.get("revision")
        s.atomic_json(path, request)
        if is_clone(request["engine"]):
            if self.clone_session is None:
                self.clone_session = EngineSession(self, ident, request, folder)
            self.clone_session.generate(request)
        else:
            try:
                self.run(ident, [runtime(request["engine"]), "-m", "app.engine_runner", str(path)], progress_file=progress_file)
            finally:
                if progress_file is not None:
                    progress_file.unlink(missing_ok=True)
                shutil.rmtree(folder / "asr-work", ignore_errors=True)
                release_temporary_memory()

    def execute(self, job):
        self.clone_session = None
        if job.get("snapshot", {}).get("engine") in PROFILES:
            folder = s.DATA/"jobs"/job["id"]
            for stale in folder.glob("*.floating.wav"):
                stale.unlink(missing_ok=True)
            for stale in folder.glob("drama3-work-*"):
                if stale.is_symlink(): stale.unlink()
                elif stale.is_dir(): shutil.rmtree(stale)
        try:
            self._execute(job)
        finally:
            self.close_clone()

    def synthesize(self, ident, request, folder):
        """Try one whole utterance; split only an overloaded, unfinished part."""
        output = Path(request["output"])
        plan_path = output.with_suffix(".parts.json")
        project = s.get("job", ident)["snapshot"]
        request["dtype"] = project.get("dtype", CATALOG[request["engine"]].get("dtype", "float32"))
        if request["engine"] == "omnivoice":
            request["omnivoice_profile"] = project.get("omnivoice_profile", LEGACY_PROFILE)
            request["omnivoice_seed"] = project.get("omnivoice_seed")
        if request["engine"] in PROFILES:
            request["quality_profile"] = project.get("quality_profile", PROFILES[request["engine"]])
            request["model_seed"] = project.get("model_seed", 0)
        context = {key: request.get(key) for key in ("text", "engine", "dtype", "language", "reference_text", "voice_style", "expressiveness", "reaction")}
        if maximum_quality(request):
            context.update(omnivoice_profile=request["omnivoice_profile"], omnivoice_seed=request["omnivoice_seed"])
        if request["engine"] in PROFILES:
            context.update(quality_profile=request["quality_profile"], model_seed=request["model_seed"])
        context["reference_sha256"] = s.digest(request["reference"])
        fingerprint = hashlib.sha256(json.dumps(context, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        try:
            plan = json.loads(plan_path.read_text())
            if (plan.get("fingerprint") != fingerprint or
                    "".join(part["text"] for part in plan["parts"]) != request["text"] or
                    not all(re.fullmatch(r"0(?:-\d+)*", part["key"]) for part in plan["parts"])):
                raise ValueError("Plano de síntese incompatível.")
        except (OSError, ValueError, KeyError, TypeError):
            plan = {"fingerprint": fingerprint, "parts": [{"key":"0", "text":request["text"]}]}
            for stale in folder.glob(output.stem+".part-*"):
                stale.unlink(missing_ok=True)
            plan_path.unlink(missing_ok=True)
        if request["engine"] in CPU_MODELS and not request.get("reaction") and not plan_path.exists():
            chunks = list(split_text(request["text"], maximum=160))
            if len(chunks) > 1:
                plan["parts"] = [{"key": f"0-{i}", "text": chunk} for i, chunk in enumerate(chunks)]
                s.atomic_json(plan_path, plan)
        paths = []
        start, span, label = self.progress_scope
        total_chars = max(1, sum(len(part["text"]) for part in plan["parts"]))
        done_chars = 0
        for index, part in enumerate(plan["parts"]):
            self.check(ident)
            part_start, part_span = start+span*done_chars/total_chars, span*len(part["text"])/total_chars
            self.begin_progress(ident, part_start, part_span, label+(f" · parte {index+1} de {len(plan['parts'])}" if len(plan["parts"]) > 1 else ""))
            target = output if part["key"] == "0" else output.with_name(output.stem+".part-"+part["key"]+".wav")
            if not audio_valid(target):
                try:
                    before = time.monotonic()
                    self.engine(ident, {**request, "text":part["text"], "output":str(target)}, folder)
                    if request["engine"] in CPU_MODELS:
                        with wave.open(str(target), "rb") as audio:
                            seconds = audio.getnframes()/audio.getframerate()
                        self.generated_audio = getattr(self, "generated_audio", 0) + seconds
                        self.synthesis_time = getattr(self, "synthesis_time", 0) + time.monotonic() - before
                        self.update(ident, generated_seconds=round(self.generated_audio, 2),
                                    synthesis_seconds=round(self.synthesis_time, 2),
                                    speed=round(self.generated_audio / max(0.001, self.synthesis_time), 4))
                except (MemoryUnavailable, TextCapacityExceeded) as exc:
                    # A failure while loading the model is not caused by text.
                    # A confirmed WAV is already complete even if its reply failed.
                    divided = False
                    if (self.clone_session is not None or isinstance(exc, TextCapacityExceeded)) and getattr(exc, "allow_split", True) and not audio_valid(target) and not request.get("reaction") and len(part["text"]) > 64:
                        smaller = list(split_text(part["text"], maximum=max(32, len(part["text"])//2)))
                        if len(smaller) > 1:
                            plan["parts"][index:index+1] = [{"key":part["key"]+"-"+str(i), "text":text} for i, text in enumerate(smaller)]
                            s.atomic_json(plan_path, plan)
                            divided = True
                    if isinstance(exc, TextCapacityExceeded) and not divided:
                        raise ValueError("Um trecho ultrapassa a capacidade do modelo e não pode ser dividido sem cortar uma palavra. Revise esse trecho.") from exc
                    raise
                if not audio_valid(target):
                    checkpoint_audio(target)
            paths.append(target)
            done_chars += len(part["text"])
            self.update(ident, progress=round(start+span*done_chars/total_chars, 1), stage=label+" · fala confirmada")
        self.progress_scope = (start, span, label)
        if plan_path.exists():
            temporary = output.with_name(output.stem+".joining.wav")
            with wave.open(str(paths[0]), "rb") as first:
                sample_rate = first.getframerate()
            self.concatenate(paths, temporary, ident, sample_rate)
            os.replace(temporary, output)
            checkpoint_audio(output)

    def prepare_references(self, ident, project, folder):
        # ASR exits before cloning; Chatterbox does not need a transcript.
        reference_seconds = CATALOG[project["engine"]].get("reference_seconds", 30)
        reference_hz = CATALOG[project["engine"]].get("reference_hz", 24000)
        sample_width = 3 if high_precision(project) or maximum_quality(project) else 2
        source_hashes = {}
        for segment in project["segments"]:
            if segment.get("pause_ms") is not None:
                continue
            needs_text = needs_reference_text(project["engine"], project.get("voice_style", "natural"), bool(segment.get("reaction")))
            character = segment.get("character")
            if not character or not character.get("reference"):
                raise ValueError("Escolha uma voz com gravação de referência para gerar a fala e as reações.")
            source = s.safe_path(character["reference"]["path"])
            transcript = character.get("reference_text", "").strip()
            language = character.get("language", project["language"])
            asr_revision = require(DEFAULT_ASR_MODEL, "asr").get("revision") if needs_text and not transcript else None
            if source not in source_hashes:
                source_hashes[source] = s.digest(source)
            key = json.dumps([source_hashes[source], language, transcript,
                              [DEFAULT_ASR_MODEL, asr_revision] if needs_text and not transcript else None,
                              "reference-v2" if needs_text else "reference-audio-v1"])
            if reference_seconds != 30 or reference_hz != 24000:
                key += json.dumps([reference_seconds, reference_hz])
            if sample_width != 2:
                key += json.dumps(["reference-pcm", sample_width])
            import hashlib
            cache = s.DATA / "cache" / "voice-reference" / hashlib.sha256(key.encode()).hexdigest()
            cache.mkdir(parents=True, exist_ok=True)
            audio, meta_file = cache / "reference.wav", cache / "prepared.json"
            try:
                prepared = json.loads(meta_file.read_text())
                valid = audio.is_file() and prepared["sha256"] == s.digest(audio) and (not needs_text or bool(prepared["text"].strip()))
            except (OSError, ValueError, KeyError):
                valid = False
            if not valid:
                self.update(ident, stage="Preparando a gravação da sua voz")
                duration = probe(source)["duration"]
                if needs_text and transcript and duration > reference_seconds + 0.1:
                    raise ValueError(f"Com transcrição manual, use uma referência de até {reference_seconds} segundos. Deixe a transcrição vazia para preparar um trecho automaticamente.")
                temporary = cache / "reference.partial.wav"
                self.convert_audio(ident, source, temporary, "-map", "0:a:0", "-t", str(reference_seconds), "-vn", sample_rate=reference_hz, sample_width=sample_width)
                with wave.open(str(temporary)) as wav:
                    seconds = wav.getnframes() / wav.getframerate()
                if seconds < 3:
                    raise ValueError(f"Use uma gravação com pelo menos 3 segundos de fala clara e até {reference_seconds} segundos, com uma pessoa e sem música.")
                os.replace(temporary, audio)
                if needs_text and not transcript:
                    self.update(ident, stage="Transcrevendo sua gravação automaticamente na CPU")
                    cues_file = cache / "transcript.json"
                    self.engine(ident, {"engine": DEFAULT_ASR_MODEL, "language": language,
                                       "source": str(audio), "output": str(cues_file)}, folder)
                    transcript = " ".join(c["text"] for c in json.loads(cues_file.read_text())).strip()
                    if not transcript:
                        raise ValueError("Não encontrei fala na gravação. Envie uma amostra mais clara ou informe a transcrição nas opções da voz.")
                prepared = {"text": transcript, "sha256": s.digest(audio), "seconds": seconds,
                            "automatic": not bool(character.get("reference_text", "").strip())}
                s.atomic_json(meta_file, prepared)
            character["prepared_reference"] = audio.relative_to(s.DATA).as_posix()
            character["prepared_reference_text"] = prepared["text"]
            if needs_text and character.get("reference_id") and segment.get("character_id"):
                s.put("reference_preparation", {"id": segment["character_id"]+"-"+str(character["number"]),
                       "owner_username": project.get("owner_username"), "text": prepared["text"],
                       "seconds": prepared["seconds"], "automatic": prepared["automatic"]})
        self.update(ident, snapshot=project)

    def _execute(self, job):
        ident = job["id"]
        project = job["snapshot"]
        folder = s.DATA / "jobs" / ident
        folder.mkdir(parents=True, exist_ok=True)
        self.begin_progress(ident, 0, 0, "Preparando")
        if project["mode"] == "asr":
            self.begin_progress(ident, 0, 95, "Transcrição")
            output = folder / "cues.json"
            self.engine(ident, {"engine": project["asr_engine"], "language": project["language"], "source": str(s.safe_path(project["media"]["path"])), "output": str(output)}, folder)
            cues = json.loads(output.read_text(encoding="utf-8"))
            if not cues:
                raise ValueError("Nenhuma fala detectada. Confira o áudio e o idioma.")
            self.finish_subtitles(ident, cues)
            return
        if project.get("automatic_dub") and not project["segments"]:
            self.prepare_dubbing(ident, project, folder)
        if is_clone(project["engine"]):
            self.prepare_references(ident, project, folder)
        parts = []
        sample_rate = project.get("output_sample_rate", CATALOG[project["engine"]].get("sample_rate", 24000))
        sample_width = project.get("output_sample_width", 2)
        cues = []
        cursor = 0
        timed_groups = {}
        segments = project["segments"]
        weights = [max(1, len(segment.get("text", ""))) if segment.get("pause_ms") is None else 1 for segment in segments]
        total_weight = max(1, sum(weights))
        done_weight = 0
        last_speech = max((i for i, segment in enumerate(segments)
                           if segment.get("pause_ms") is None), default=-1)
        for index, segment in enumerate(segments):
            self.check(ident)
            label = f"Trecho {index+1} de {len(segments)}"
            self.begin_progress(ident, 85*done_weight/total_weight, 85*weights[index]/total_weight, label)
            policy = render_policy(project, segment)
            if policy is not None:
                marker = folder / f"render-{index:06d}.json"
                try:
                    current = json.loads(marker.read_text()) == policy
                except (OSError, ValueError):
                    current = False
                if not current:
                    for prefix in ("raw", "segment"):
                        for suffix in ("wav", "json"):
                            (folder / f"{prefix}-{index:06d}.{suffix}").unlink(missing_ok=True)
                    # Save before rendering, so an interrupted confirmation
                    # still reuses a new raw checkpoint on the next attempt.
                    s.atomic_json(marker, policy)
            target = folder / f"segment-{index:06d}.wav"
            valid = audio_valid(target)
            if valid and index == last_speech:
                self.close_clone()
            if not valid:
                tmp = folder / f"temporary-{index}.wav"
                if segment.get("pause_ms") is not None:
                    with wave.open(str(tmp), "wb") as wav:
                        wav.setnchannels(1); wav.setsampwidth(sample_width); wav.setframerate(sample_rate)
                        frames = round(segment["pause_ms"]*sample_rate/1000)
                        while frames:
                            self.check(ident)
                            chunk = min(frames, sample_rate)
                            wav.writeframesraw(b"\0"*(sample_width*chunk)); frames -= chunk
                else:
                    raw = folder / f"raw-{index:06d}.wav"
                    character = segment.get("character")
                    if not audio_valid(raw):
                        text = synthesis_text(segment["reaction"], project["engine"], segment["language"]) if segment.get("reaction") else segment["text"]
                        if project["engine"] == "diagnostic":
                            text_file = folder / "spoken.txt"
                            text_file.write_text(text, encoding="utf-8")
                            self.run(ident, [shutil.which("espeak-ng") or shutil.which("espeak"), "-v", "pt-br" if segment["language"]=="pt-BR" else "en-us", "-f", str(text_file), "-w", str(raw)])
                        else:
                            self.synthesize(ident, {"engine": project["engine"], "language": segment["language"], "text": text, "reaction": segment.get("reaction"), "reference": str(s.safe_path(character["prepared_reference"])), "reference_text": character["prepared_reference_text"], "expressiveness": project.get("expressiveness", 0.7), "voice_style": project.get("voice_style", "natural"), "output": str(raw), "checkpoint": True}, folder)
                        if not audio_valid(raw):
                            checkpoint_audio(raw)
                    if index == last_speech:
                        self.close_clone()
                    self.update(ident, stage=label+" · Ajustando o áudio")
                    filters = []
                    if segment["rate"] != 1:
                        filters.append(f"atempo={segment['rate']}")
                    if segment["volume"] != 0:
                        filters.append(f"volume={segment['volume']}dB")
                    self.convert_audio(ident, raw, tmp, *( ["-af", ",".join(filters)] if filters else [] ), sample_rate=sample_rate, sample_width=sample_width)
                os.replace(tmp, target)
                checkpoint_audio(target)
            with wave.open(str(target), "rb") as wav:
                duration_ms = round(wav.getnframes()*1000/wav.getframerate())
            if project["mode"] == "dub":
                key = segment.get("cue_index", index)
                group = timed_groups.setdefault(key, {"start_ms": segment["start_ms"], "end_ms": segment["end_ms"], "paths": [], "text": []})
                group["paths"].append(target)
                if caption(segment):
                    group["text"].append(caption(segment))
            else:
                parts.append(target)
                if caption(segment):
                    cues.append({"start_ms": cursor, "end_ms": cursor+duration_ms, "text": caption(segment)})
                cursor += duration_ms
            done_weight += weights[index]
            self.update(ident, progress=round(85*done_weight/total_weight, 1), stage=label+" · concluído")
        self.close_clone()
        self.update(ident, progress=90, stage="Montando exportação")
        joined = folder / "joined.wav"
        if project["mode"] == "dub":
            for index, group in enumerate(timed_groups.values()):
                target = folder / f"cue-{index:06d}.wav"
                self.concatenate(group["paths"], target, ident, sample_rate, sample_width)
                with wave.open(str(target), "rb") as wav:
                    duration_ms = wav.getnframes()*1000/wav.getframerate()
                window = group["end_ms"]-group["start_ms"]
                ratio = duration_ms/window
                if ratio > 1.1 and not project.get("automatic_dub"):
                    raise ValueError(f"Trecho {index+1} excede a janela em mais de 10%. Edite o texto ou os tempos e gere uma nova versão; nenhuma palavra foi cortada.")
                if ratio > 1:
                    # FFmpeg may add a few samples during tempo adjustment.
                    # Measure the result so contiguous cues never drift later.
                    for attempt in range(3):
                        fitted = folder / f"fitted-{index}-{attempt}.wav"
                        factor = ratio*1.01
                        factors = []
                        while factor > 2:
                            factors.append("atempo=2"); factor /= 2
                        factors.append(f"atempo={factor}")
                        self.convert_audio(ident, target, fitted, "-af", ",".join(factors), sample_rate=sample_rate, sample_width=sample_width)
                        target = fitted
                        with wave.open(str(target), "rb") as wav:
                            ratio = wav.getnframes()*1000/wav.getframerate()/window
                        if ratio <= 1:
                            break
                    else:
                        raise ValueError(f"Trecho {index+1} não coube no intervalo. Revise os tempos; nenhuma palavra foi cortada.")
                parts.append((target, group["start_ms"]))
                cues.append({"start_ms": group["start_ms"], "end_ms": group["end_ms"], "text": " ".join(group["text"])})
            self.timeline(parts, joined, round(project["media"]["duration"]*sample_rate), ident, sample_rate, sample_width)
        else:
            self.concatenate(parts, joined, ident, sample_rate, sample_width)
        extension = "mp4" if project["mode"] == "dub" else project.get("format", "wav")
        output = s.DATA / "exports" / f"{ident}.{extension}"
        temporary = output.with_name(ident + ".partial." + extension)
        if project["mode"] == "dub":
            source = s.safe_path(project["media"]["path"])
            has_video = project["media"].get("video")
            args = ffargs("-i", source, "-i", joined) if has_video else ffargs("-f", "lavfi", "-i", "color=c=0x0b1521:s=1280x720:r=25", "-i", joined)
            if project.get("background"):
                args += ["-i", str(s.safe_path(project["background"]["path"])), "-filter_complex", "[1:a]volume=1[v];[2:a]volume=0.7[b];[v][b]amix=inputs=2:duration=first:normalize=0[a]", "-map", "0:v:0", "-map", "[a]"]
            else:
                args += ["-map", "0:v:0", "-map", "1:a:0"]
            video = next((x for x in project["media"].get("streams", []) if x["type"] == "video"), {})
            if video.get("codec") == "h264" and video.get("pixel_format") == "yuv420p":
                args += ["-c:v", "copy"]
            else:
                args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-threads", os.getenv("SAL0_THREADS", "4")]
            args += ["-c:a", "aac", *(["-b:a", "256k" if sample_rate >= 32000 else "144k"] if high_precision(project) else []), "-t", str(project["media"]["duration"]), "-movflags", "+faststart", str(temporary)]
        else:
            codec = {"wav": "pcm_s24le", "flac": "flac", "mp3": "libmp3lame", "opus": "libopus"}[extension]
            # MPEG-2 MP3 and AAC-LC at native 24 kHz mono top out at 160/144k;
            # larger requests are silently limited by the encoders.
            encoding = {"mp3": ["-b:a", "320k" if sample_rate >= 32000 else "160k", "-compression_level", "0"], "opus": ["-b:a", "192k", "-compression_level", "10"]}.get(extension, []) if high_precision(project) else []
            args = ffargs("-i", joined, *(["-t", "5"] if project.get("preview") else []), "-c:a", codec, *encoding, temporary)
        self.update(ident, progress=95, stage="Exportando o arquivo final")
        self.run(ident, args)
        os.replace(temporary, output)
        if project.get("preview"):
            self.update(ident, outputs=[{"path": output.relative_to(s.DATA).as_posix(), "name": project["output_name"]+".wav", "type": "audio"}])
            return
        self.finish_subtitles(ident, cues, [{"path": output.relative_to(s.DATA).as_posix(), "name": f"{project.get('output_name', project['name'])}.{extension}", "type": "video" if extension=="mp4" else "audio"}])

    def prepare_dubbing(self, ident, project, folder):
        """Transcribe the source once and freeze timed speech before cloning."""
        from .script import compile_script
        output = folder / "video-transcript.json"
        if not output.is_file():
            self.update(ident, stage="Transcrevendo a fala original para dublagem automática")
            temporary = folder / "video-transcript.partial.json"
            self.engine(ident, {"engine": project.get("asr_engine", DEFAULT_ASR_MODEL), "language": project["language"], "source": str(s.safe_path(project["media"]["path"])), "output": str(temporary)}, folder)
            os.replace(temporary, output)
        cues = json.loads(output.read_text(encoding="utf-8"))
        if not cues:
            raise ValueError("Não encontrei fala no vídeo. Confira o áudio e o idioma escolhido.")
        segments, previous_end = [], 0
        for cue_index, cue in enumerate(cues):
            start = max(previous_end, int(cue["start_ms"]))
            end = min(round(project["media"]["duration"]*1000), int(cue["end_ms"]))
            if not cue["text"].strip():
                continue
            if end <= start:
                raise ValueError("A transcrição contém fala sem intervalo utilizável. Revise os tempos das legendas antes de dublar.")
            # Transcribed brackets are literal speech, never script controls.
            source = cue["text"].replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
            parsed = compile_script(source, project["language"], project.get("character_id"), project.get("rate", 1))
            for item in parsed:
                segment = {**item, "cue_index": cue_index, "start_ms": start, "end_ms": end}
                if project.get("default_character"):
                    segment["character"] = dict(project["default_character"])
                segments.append(segment)
            previous_end = end
        if not segments:
            raise ValueError("Não encontrei trechos de fala utilizáveis no vídeo.")
        project["segments"] = segments
        project["cues"] = cues
        self.update(ident, snapshot=project, cues=cues)

    def convert_audio(self, ident, source, output, *filters, sample_rate=24000, sample_width=2):
        if sample_width == 2:
            self.run(ident, ffargs(*input_args(source), *filters, "-ar", str(sample_rate), "-ac", "1", "-c:a", "pcm_s16le", output))
            return
        if sample_width != 3:
            raise ValueError("Precisão de áudio não suportada.")
        # FFmpeg writes extensible WAV headers for 24-bit audio; Python 3.11's
        # wave module cannot read them. Wrap raw PCM in a standard RIFF header,
        # keeping every 24-bit sample and reading at most one second at a time.
        raw = Path(output).with_suffix(".pcm")
        try:
            self.run(ident, ffargs(*input_args(source), *filters, "-ar", str(sample_rate), "-ac", "1", "-c:a", "pcm_s24le", "-f", "s24le", raw))
            if raw.stat().st_size % sample_width:
                raise ValueError("Áudio de 24 bits incompleto; o trecho não foi confirmado.")
            with raw.open("rb") as source_pcm, wave.open(str(output), "wb") as out:
                out.setnchannels(1); out.setsampwidth(sample_width); out.setframerate(sample_rate)
                while block := source_pcm.read(sample_rate*sample_width):
                    self.check(ident)
                    out.writeframesraw(block)
        finally:
            raw.unlink(missing_ok=True)

    def concatenate(self, paths, output, ident, sample_rate=24000, sample_width=None):
        if sample_width is None:
            with wave.open(str(paths[0]), "rb") as first:
                sample_width = first.getsampwidth()
        with wave.open(str(output), "wb") as out:
            out.setnchannels(1); out.setsampwidth(sample_width); out.setframerate(sample_rate)
            for path in paths:
                self.check(ident)
                with wave.open(str(path), "rb") as inp:
                    if (inp.getnchannels(), inp.getsampwidth(), inp.getframerate()) != (1, sample_width, sample_rate):
                        raise ValueError("Os trechos de áudio têm formatos incompatíveis.")
                    while block := inp.readframes(sample_rate):
                        self.check(ident)
                        out.writeframesraw(block)

    def timeline(self, parts, output, frames, ident, sample_rate=24000, sample_width=2):
        # Disk-based timeline, constant memory. Overlap is rejected during submission.
        with wave.open(str(output), "wb") as out:
            out.setnchannels(1); out.setsampwidth(sample_width); out.setframerate(sample_rate)
            cursor = 0
            for path, start in parts:
                self.check(ident)
                gap = round(start*sample_rate/1000)-cursor
                while gap > 0:
                    self.check(ident)
                    n = min(gap, sample_rate); out.writeframesraw(b"\0"*(sample_width*n)); gap -= n; cursor += n
                with wave.open(str(path), "rb") as inp:
                    if (inp.getnchannels(), inp.getsampwidth(), inp.getframerate()) != (1, sample_width, sample_rate):
                        raise ValueError("Os trechos de áudio têm formatos incompatíveis.")
                    while block := inp.readframes(sample_rate):
                        self.check(ident)
                        out.writeframesraw(block); cursor += len(block)//sample_width
            while cursor < frames:
                self.check(ident)
                n = min(frames-cursor, sample_rate); out.writeframesraw(b"\0"*(sample_width*n)); cursor += n

    def finish_subtitles(self, ident, cues, outputs=None):
        self.update(ident, progress=99, stage="Salvando as legendas e os arquivos finais")
        outputs = outputs or []
        project = s.get("job", ident).get("snapshot", {})
        name = project.get("output_name", "legendas")
        for extension in ("srt", "vtt"):
            path = s.DATA / "exports" / f"{ident}.{extension}"
            path.write_text(subtitles(cues, vtt=extension=="vtt"), encoding="utf-8")
            outputs.append({"path": path.relative_to(s.DATA).as_posix(), "name": f"{name}.{extension}", "type": "subtitle"})
        self.update(ident, outputs=outputs, cues=cues, subtitle_alignment="Tempos por trecho; revisão humana necessária.")

