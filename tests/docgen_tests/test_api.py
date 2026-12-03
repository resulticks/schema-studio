import io
import json
import time
import zipfile

from fastapi.testclient import TestClient


def _client():
    import importlib

    import docgen.main
    importlib.reload(docgen.main)
    return TestClient(docgen.main.app)


def test_health_providers():
    c = _client()
    assert c.get("/health").json()["status"] == "ok"
    providers = {p["provider"]: p for p in c.get("/v1/providers").json()}
    assert providers["heuristic"]["configured"] is True
    assert set(providers) == {"heuristic", "anthropic", "openai", "gemini", "hosted"}


def test_parse_endpoint(example):
    c = _client()
    r = c.post("/v1/parse", files={"file": ("hospital.dbml", example("hospital.dbml"))})
    assert r.status_code == 200, r.text
    assert r.json()["input_format"] == "dbml" and r.json()["summary"]["tables"] == 14


def test_sync_job_and_downloads(example):
    c = _client()
    r = c.post("/v1/jobs?wait=true", files={"file": ("hospital.md", example("hospital.md"))},
               data={"options": json.dumps({"domain_hint": "hospital", "author": "Data Team"})})
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["status"] == "completed" and job["input_format"] == "markdown"
    assert len(job["files"]) == 7
    for f in job["files"]:
        assert c.get(f["download_url"]).status_code == 200
    z = c.get(f"/v1/jobs/{job['job_id']}/download")
    assert z.status_code == 200
    assert len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == 7


def test_async_job(example):
    with _client() as c:
        job = c.post("/v1/jobs", files={"file": ("x.csv", example("hospital.csv"))}).json()
        for _ in range(100):
            job = c.get(f"/v1/jobs/{job['job_id']}").json()
            if job["status"] in ("completed", "failed"):
                break
            time.sleep(0.05)
        assert job["status"] == "completed", job
        assert job["progress"]["tables_done"] == job["progress"]["tables_total"] == 14


def test_errors(example, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    c = _client()
    r = c.post("/v1/jobs", files={"file": ("a.json", example("hospital.json"))},
               data={"options": json.dumps({"provider": "openai"})})
    assert r.status_code == 422 and "OPENAI_API_KEY" in r.text
    assert c.post("/v1/jobs", files={"file": ("a.json", "{}")}, data={"options": "not json"}).status_code == 422
    bad = c.post("/v1/jobs?wait=true", files={"file": ("a.csv", "x,y\n1,2\n")}).json()
    assert bad["status"] == "failed" and "table and column" in bad["error"]
    assert c.get("/v1/jobs/nope/files/..%2F..%2Fetc%2Fpasswd").status_code == 404


def test_job_with_descriptions_sheet(example):
    c = _client()
    r = c.post("/v1/jobs?wait=true",
               files={"file": ("landscape_v132.json", example("landscape_v132.json")),
                      "descriptions": ("d.csv", example("landscape_v132_descriptions.csv"))})
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["status"] == "completed", job
    assert job["summary"]["tables"] == 17 and job["summary"]["sources"] == 4      # Lead excluded by the sheet
    r = c.post("/v1/parse", files={"file": ("landscape_v132.md", example("landscape_v132.md"))})
    assert r.json()["summary"]["associations"] == 4
