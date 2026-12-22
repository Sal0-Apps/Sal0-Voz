"""Replay the immutable job input, including when its project changes."""
from app import storage as s
from app.main import replace_cast

def cast(client):
    media = s.put("media", {"audio": True, "path": "media/demo.wav", "duration": 6,
                             "owner_username": "admin"})
    voices = [client.post("/api/characters", json={"name": name, "reference_id": media["id"]}).json()["id"]
              for name in ("Ana", "Bia", "Caio")]
    return media, voices

def test_historical_text_and_separate_versions(owner):
    _, voices = cast(owner)
    text = "Olá!\n[pausa=300ms][personagem=" + voices[0] + "]Até amanhã."
    body = {"name": "Original", "text": text, "format": "flac", "rate": 1.1, "character_id": voices[0],
            "engine": "f5-br", "audio_name": "um"}
    project = owner.post("/api/projects", json=body).json()
    url = "/api/projects/" + project["id"]
    job = owner.post(url + "/generate").json()
    owner.put(url, json={**body, "text": "Outro roteiro."}).raise_for_status()
    saved = owner.get("/api/jobs/" + job["id"] + "/input").json()
    assert saved["text"] == text and "segments" not in saved and "model_path" not in saved
    response = owner.post("/api/voice-versions", json={"source": "job", "ident": job["id"],
                                                       "voices": [*voices[1:], voices[2]]})
    assert response.status_code == 200, response.text
    jobs = response.json()["jobs"]
    assert len(jobs) == 2
    for item, voice in zip(jobs, voices[1:]):
        copy = s.get("job", item["id"])["snapshot"]
        assert copy["id"] != project["id"]
        assert copy["text"] == text.replace(voices[0], voice)
        assert copy["rate"] == 1.1 and copy["format"] == "flac" and copy["engine"] == "f5-br"
        assert copy["segments"][1]["pause_ms"] == 300
        assert all(c["character_id"] == voice for c in copy["segments"])
    assert owner.get(url).json()["text"] == "Outro roteiro."
    assert owner.get("/api/jobs/" + job["id"] + "/input").json() == saved
    assert replace_cast(r"\[personagem=antigo\]", "novo") == r"\[personagem=antigo\]"

def test_dub_and_invalid_cast(owner):
    media, voices = cast(owner)
    data = {"name":"Cena", "mode":"dub", "character_id":voices[0], "media_id":media["id"],
            "cues":[{"text":"Bom dia!", "start_ms":0, "end_ms":1700, "character_id":voices[0]}]}
    p = owner.post("/api/projects", json=data).json()
    request = {"source":"project", "ident":p["id"], "voices":[voices[1], "0"*32]}
    assert owner.post("/api/voice-versions", json=request).status_code == 404
    assert not owner.get("/api/jobs").json()
    result = owner.post("/api/voice-versions", json={**request, "voices": voices[1:]})
    assert result.status_code == 200, result.text
    for j, voice in zip(result.json()["jobs"], voices[1:]):
        saved = s.get("job", j["id"])["snapshot"]
        assert saved["cues"][0]["character_id"] == voice
        assert saved["media_id"] == media["id"] and saved["cues"][0]["end_ms"] == 1700
    assert s.get("project",p["id"])["cues"] == data["cues"]

def test_access_to_recipes(owner):
    _, voices = cast(owner)
    p = owner.post("/api/projects",json={"name":"Privado", "text":"Teste", "character_id":voices[0]}).json()
    j = owner.post("/api/projects/"+p["id"]+"/generate").json()
    owner.post("/api/users",json={"username":"autor","password":"senha-forte-123","role":"user"}).raise_for_status()
    owner.post("/api/auth/logout")
    owner.post("/api/auth/login",json={"username":"autor","password":"senha-forte-123"}).raise_for_status()
    assert owner.get("/api/jobs/"+j["id"]+"/input").status_code == 403
    for kind, ident in [("project",p["id"]),("job",j["id"])]:
        assert owner.post("/api/voice-versions",json={"source":kind,"ident":ident,"voices":voices}).status_code==403

def test_text_search_before_paging(owner):
    original = owner.post("/api/projects", json={"name":"Locução", "text":"Um dia em Brasília, 100%."}).json()
    owner.post("/api/projects", json={"name":"Outro","text":"Texto diferente."})
    for key in ("BRASILIA", "100%", "locucao"):
        result = owner.get("/api/projects", params={"q":key, "limit":1}).json()
        assert [p["id"] for p in result] == [original["id"]]


def test_precision_models_and_upgrade(monkeypatch):
    from app.catalog import DEFAULT_MODELS, CATALOG
    from app.model_manager import auto_models
    monkeypatch.setenv("SAL0_AUTO_MODELS","moss-nano,whisper-large-v3-turbo,kitten-2,omnivoice-br,pocket-6")
    assert auto_models() == DEFAULT_MODELS
    assert {"pocket-24","f5-br"} <= set(auto_models())
    assert "languages/portuguese_24l/model.safetensors" in CATALOG["pocket-24"]["files"]
    assert CATALOG["pocket-24"]["gated"] and CATALOG["f5-br"]["reference_text"]
