
from app import storage as s
from app.catalog import CATALOG, DEFAULT_MODELS, models_needed
from app.cpu_models import BR, KITTEN, MOSS, POCKET, CPU_MODELS
from app.engine_policy import choose_profile
from app.model_manager import ModelManager, auto_models
from app.reactions import synthesis_text
from app.resources import ProcessInterrupted
from app.worker import Worker


def test_upgrade_and_independent_downloads(data, monkeypatch):
    monkeypatch.setenv("SAL0_AUTO_MODELS", "qwen-1.7b,qwen-0.6b,whisper-large-v3-turbo")
    monkeypatch.setenv("SAL0_AUTO_DOWNLOAD_MODELS", "1")
    assert auto_models() == DEFAULT_MODELS
    manager = ModelManager()
    monkeypatch.setattr(manager, "loop", lambda: None)
    manager.start()
    manager.stop()
    assert manager.status(POCKET)["status"] == "access"
    for engine in [MOSS, BR, KITTEN, "whisper-large-v3-turbo"]:
        assert manager.status(engine)["status"] == "queued"
    assert not manager.status("qwen-1.7b")
    monkeypatch.setenv("SAL0_AUTO_MODELS", "moss-nano")
    assert auto_models() == (MOSS,)


def test_cpu_profiles_and_reactions():
    for engine in CPU_MODELS:
        profile = choose_profile({"engine": engine}, available=8*1024**3)
        assert profile["engine"] == engine and profile["dtype"] == CATALOG[engine]["dtype"]
        job = {"engine": engine, "mode": "tts", "segments": [{"character":{"reference":{"path":"audio"}}}]}
        assert ("whisper-large-v3-turbo" in models_needed(job)) == (engine in (BR, KITTEN, "f5-br"))
    assert synthesis_text("risada", KITTEN) == "<laugh>"
    assert synthesis_text("suspiro", BR) == "[sigh]"


def test_exhaustion_survives_restart(data, monkeypatch):
    worker = Worker()
    job = s.put("job", {"status":"running", "snapshot":{"mode":"tts","engine":MOSS}})
    ident = job["id"]
    for _ in range(4):
        worker.update(ident, status="running")
        worker.retry(ident, ProcessInterrupted("out of memory"))
    assert s.get("job", ident)["automatic_retries"] == 3
    monkeypatch.setattr(worker, "loop", lambda: None)
    worker.start()
    worker.stop()
    assert s.get("job", ident)["status"] == "failed"


def test_comparison_keeps_original_project(owner):
    media = s.put("media", {"audio":True,"path":"media/ref.wav","owner_username":"admin"})
    voice = owner.post("/api/characters", json={"name":"Voz","reference_id":media["id"]}).json()
    project = owner.post("/api/projects", json={"name":"Original","text":"Minha primeira frase. "*25,
                                               "character_id":voice["id"]}).json()
    url = "/api/projects/" + project["id"] + "/generate"
    job = owner.post(url+"?preview=true&compare=kitten-2")
    assert job.status_code == 200, job.text
    snapshot = s.get("job", job.json()["id"])["snapshot"]
    assert snapshot["engine"] == KITTEN and snapshot["format"] == "wav"
    assert len(snapshot["segments"][0]["text"]) <= 81
    assert s.get("project", project["id"]) == project
    assert owner.post(url+"?compare=kitten-2").status_code == 400
    assert owner.post(url+"?preview=true&compare=pocket-6").status_code == 400


def test_offline_inference_in_child():
    import ctypes.util
    import subprocess
    import sys
    import pytest
    if sys.platform != "linux" or not ctypes.util.find_library("seccomp"):
        pytest.skip("Requires libseccomp in the Linux image")
    subprocess.run([sys.executable, "-c", """
import socket
from app.offline import restrict_network
restrict_network()
for family in (socket.AF_INET, socket.AF_INET6):
    try:
        socket.socket(family)
    except PermissionError:
        continue
    raise AssertionError("Internet socket allowed in offline mode")
a, b = socket.socketpair()
a.send(b'OK')
assert b.recv(2) == b'OK'
"""], check=True)


def test_kitten_recovers_once_with_same_speaker_and_text(monkeypatch):
    from subprocess import CompletedProcess
    from app import kitten_engine as engine
    from app.engine_progress import progress_to
    import pytest

    command = ["kitten-tts", "--offline", "--voice", "Sal0", "--text", "Olá!"]
    attempts = []
    events = []
    def execute(args, **kwargs):
        attempts.append(args)
        if len(attempts) == 1:
            return CompletedProcess(args, 1, stderr="kitten-tts: invalid logits\n")
        return CompletedProcess(args, 0, stdout="ok")

    monkeypatch.setattr(engine.subprocess, "run", execute)
    with progress_to(events.append):
        assert engine.run_native(command, {}).stdout == "ok"
    assert attempts == [command, command + ["--no-reference"]]
    assert events == [{"phase": "kitten_recovery"}]

    for error, count in [("kitten-tts: no valid logits", 2), ("missing decoder", 1)]:
        attempts.clear()
        def fail(args, **kwargs):
            attempts.append(args)
            return CompletedProcess(args, 1, stderr=error)
        monkeypatch.setattr(engine.subprocess, "run", fail)
        with pytest.raises(ValueError):
            engine.run_native(command, {})
        assert len(attempts) == count
