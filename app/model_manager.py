"""Server-side model download manager with persistent status records."""
import json
import os
import subprocess
import sys
import threading
import time
from . import storage as s
from .catalog import CATALOG, installed, DEFAULT_MODELS
from .model_access import access_token, redact
from .cpu_models import CPU_MODELS, POCKET, POCKET24

def auto_models():
    raw = os.getenv("SAL0_AUTO_MODELS")
    selected = tuple(x.strip() for x in raw.split(",") if x.strip()) if raw is not None else DEFAULT_AUTO_MODELS
    # Existing Compose deployments retain the previous image's exact defaults.
    if selected in (("moss-nano", "whisper-large-v3-turbo", "kitten-2", "omnivoice-br", "pocket-6"),
                    ("qwen-1.7b", "qwen-0.6b", "whisper-large-v3-turbo"),
                    ("qwen-1.7b", "whisper-large-v3-turbo")):
        selected = DEFAULT_AUTO_MODELS
    return selected


DEFAULT_AUTO_MODELS = DEFAULT_MODELS


class DownloadFailure(RuntimeError):
    def __init__(self, message, transient=False):
        super().__init__(message)
        self.transient = transient


class ModelManager:
    def __init__(self):
        self.stop_event=threading.Event(); self.wake=threading.Event(); self.lock=threading.RLock(); self.thread=None; self.processes={}
    def start(self):
        if self.thread and self.thread.is_alive(): return
        self.stop_event.clear()
        for row in s.listing("model_download", limit=-1):
            if row.get("status") == "downloading":
                self._record(row["id"], status="queued", stage="Retomando download interrompido")
        if os.getenv("SAL0_AUTO_DOWNLOAD_MODELS","1").lower() not in {"0","false","no"}:
            for ident in auto_models():
                if ident and ident in CATALOG and "repo" in CATALOG[ident]:
                    current = self.status(ident)
                    if not current or current.get("status") != "cancelled":
                        self.request(ident,accept_license=True,automatic=True)
        self.thread=threading.Thread(target=self.loop,name="sal0-models",daemon=True); self.thread.start()
    def stop(self):
        self.stop_event.set(); self.wake.set()
        for process in list(self.processes.values()):
            if process.poll() is None: process.terminate()
        if self.thread: self.thread.join(timeout=10)
    def _record(self,ident,**fields):
        with self.lock:
            try: current=s.get("model_download",ident)
            except KeyError: current={}
            current.update({"id":ident,**fields,"updated":time.time()}); return s.put("model_download",current)

    def status(self,ident):
        try: return s.get("model_download",ident)
        except KeyError: return None
    def request(self,ident,accept_license=False,automatic=False):
        with self.lock:
            if ident not in CATALOG or "repo" not in CATALOG[ident]: raise ValueError("Escolha um modelo baixável.")
            if any(item["id"]==ident and item["available"] for item in installed()):
                completed={"id":ident,"status":"completed","stage":"Instalado","progress":100,"error":None,"retry_at":None}
                if self.status(ident):
                    return self._record(ident,**{k:v for k,v in completed.items() if k!="id"})
                return completed
            current=self.status(ident)
            if current and current.get("status") in {"queued","downloading"}: return current
            if automatic and current and current.get("status") == "failed":
                return current  # Backoff is handled by loop; manual retry resets attempts.
            if not accept_license: raise ValueError("Confirme a licença do modelo antes de iniciar o download.")
            if CATALOG[ident].get("gated") and not access_token():
                if automatic and ident in (POCKET, POCKET24):
                    return self._record(ident, status="access", stage="Aguardando acesso ao Hugging Face", retry_at=None, progress=0)
                raise ValueError("Este modelo exige acesso no Hugging Face. Aceite os termos na página do Pocket TTS e salve um token de leitura em Ajustes → Modelos → Acesso ao Hugging Face.")
            result=self._record(ident,status="queued",stage="Aguardando download no servidor",progress=0,error=None,automatic=automatic,started=None,finished=None,attempt=0,retry_at=None)
            self.wake.set(); return result

    def cancel(self,ident):
        with self.lock:
            current=self.status(ident)
            if not current or (current.get("status") not in {"queued","downloading"} and not current.get("retry_at")): return current or {"id":ident,"status":"idle"}
            result = self._record(ident,status="cancelled",stage="Pausado",error=None,retry_at=None,finished=time.time())
            process=self.processes.get(ident)
            if process and process.poll() is None: process.terminate()
            return result

    def _run(self,ident,args,log_path):
        env=os.environ.copy(); env.update(SAL0_DATA=str(s.DATA), HF_HUB_OFFLINE="0",TRANSFORMERS_OFFLINE="0",HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_XET="1", HF_HUB_DISABLE_PROGRESS_BARS="1", HF_HUB_ETAG_TIMEOUT="30", HF_HUB_DOWNLOAD_TIMEOUT="30")
        log_path.parent.mkdir(parents=True,exist_ok=True)
        stalled = False
        timeout = 120 if args[3] == "plan" else max(30, float(os.getenv("SAL0_DOWNLOAD_STALL_SECONDS", "180")))
        last_activity = time.monotonic()
        previous = None
        with log_path.open("ab") as stream:
            log_start = stream.tell()
            process=subprocess.Popen(args,stdout=stream,stderr=subprocess.STDOUT,env=env); self.processes[ident]=process
            try:
                while process.poll() is None and not self.stop_event.is_set():
                    if self.status(ident).get("status") == "cancelled":
                        process.terminate()
                        break
                    activity = self._progress(ident)
                    if activity != previous:
                        previous, last_activity = activity, time.monotonic()
                    if time.monotonic() - last_activity >= timeout:
                        stalled = True
                        process.terminate()
                        break
                    self.stop_event.wait(1)
                if process.poll() is None: process.terminate()
                try:
                    code=process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill(); code=process.wait()
            finally:
                if process.poll() is None:
                    process.terminate()
                    try: process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill(); process.wait()
                self.processes.pop(ident,None)
        self._check(ident)
        if stalled:
            raise DownloadFailure("O download ficou sem avanço. Os arquivos parciais foram preservados; a conexão será renovada automaticamente.", transient=True)
        if code:
            with log_path.open("rb") as stream:
                stream.seek(max(log_start, log_path.stat().st_size-4000))
                detail = stream.read().decode("utf-8", errors="replace")
            raise DownloadFailure(redact(detail) if detail else "O processo de download falhou.", transient=code == 75)
    def _progress(self, ident):
        folder = s.DATA / "models" / ident
        try:
            plan = json.loads((folder / "download-plan.json").read_text())
            total = plan["bytes"]
            downloaded = sum((folder / f).stat().st_size for f in plan["files"] if (folder / f).is_file())
            downloaded += sum(f.stat().st_size for f in folder.rglob("*.incomplete"))
            try:
                detail = json.loads((folder / "download-progress.json").read_text())
                if not isinstance(detail, dict):
                    detail = {}
            except (OSError, ValueError, TypeError):
                detail = {}
            phase = detail.get("phase", "downloading")
            relative = detail.get("current_file", "")
            stage = "Verificando o arquivo " + relative if phase == "verifying" else "Baixando " + relative if relative else "Baixando e verificando arquivos no servidor"
            with self.lock:
                if self.status(ident).get("status") == "downloading":
                    self._record(ident, downloaded_bytes=min(total, downloaded), total_bytes=total,
                                 progress=min(99, round(downloaded / max(1,total)*100, 1)),
                                 stage=stage, phase=phase, current_file=relative)
            return downloaded, phase, relative, detail.get("checked_bytes"), detail.get("heartbeat") if phase == "verifying" else None
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def _check(self, ident):
        if self.stop_event.is_set() or self.status(ident).get("status") == "cancelled":
            raise InterruptedError("Download interrompido")

    def _download(self,ident):
        folder=s.DATA/"models"/ident; folder.mkdir(parents=True,exist_ok=True); log=folder/"download.log"; plan=folder/"download-plan.json"
        (folder / "download-progress.json").unlink(missing_ok=True)
        with self.lock:
            self._check(ident)
            self._record(ident,status="downloading",stage="Consultando revisão e tamanho",progress=0,started=time.time(),error=None,retry_at=None,attempt=(self.status(ident) or {}).get("attempt",0)+1)
        needs_plan = not plan.exists()
        if not needs_plan:
            from scripts.models import validate_plan
            try:
                validate_plan(json.loads(plan.read_text()), CATALOG[ident], folder)
            except (OSError, ValueError, KeyError, TypeError):
                needs_plan = True
        if needs_plan: self._run(ident,[sys.executable,"-m","scripts.models","plan",ident],log)
        self._check(ident)
        self._record(ident,stage="Baixando pesos para o servidor",progress=0)
        self._run(ident,[sys.executable,"-m","scripts.models","install",ident,"--accept-license"],log)
        self._check(ident)
        if not (folder/"manifest.json").is_file(): raise RuntimeError("Download terminou sem manifesto de hashes.")
        with self.lock:
            self._check(ident)
            self._record(ident,status="completed",stage="Instalado no servidor",progress=100,finished=time.time(),error=None)
    def loop(self):
        while not self.stop_event.is_set():
            self.wake.clear()
            if self.stop_event.is_set():
                break
            records=s.listing("model_download",limit=-1)
            for row in records:
                if row.get("status")=="failed" and row.get("retry_at") and row["retry_at"] <= time.time():
                    with self.lock:
                        current = self.status(row["id"])
                        if current and current.get("status") == "failed" and current.get("retry_at") and current["retry_at"] <= time.time():
                            row.update(self._record(row["id"],status="queued",stage="Retomando download automaticamente",retry_at=None))
            queued=[x for x in records if x.get("status")=="queued"]
            if not queued:
                retries=[x["retry_at"] for x in records if x.get("status")=="failed" and x.get("retry_at")]
                self.wake.wait(max(.05,min(retries)-time.time()) if retries else None)
                continue
            ident=sorted(queued,key=lambda x:x.get("updated",0))[0]["id"]
            try:
                if any(item["id"]==ident and item["available"] for item in installed()):
                    self.request(ident,accept_license=True,automatic=True)
                    continue
                self._download(ident)
            except InterruptedError:
                if self.stop_event.is_set() and self.status(ident).get("status") != "cancelled":
                    self._record(ident, status="queued", stage="Aguardando reinício")
            except Exception as exc:
                current=self.status(ident) or {}
                if current.get("status")!="cancelled":
                    retry = getattr(exc, "transient", False) or (current.get("automatic") and current.get("attempt", 1) <= 3)
                    self._record(ident,status="failed",stage="Conexão interrompida; uma nova tentativa será feita" if retry else "Não foi possível preparar o modelo. Tente novamente.",error=redact(str(exc))[-4000:],finished=time.time(),retry_at=time.time()+min(300,30*2**min(4,max(0,current.get("attempt",1)-1))) if retry else None)
    def snapshot(self):
        result=[]
        for item in installed():
            if (item.get("clone") and item["id"] not in CPU_MODELS) or item.get("download_only"):
                item["legacy"] = True
            download=self.status(item["id"])
            if download: item["download"]=download
            result.append(item)
        return result
manager=ModelManager()
