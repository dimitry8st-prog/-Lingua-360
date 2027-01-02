import os
import tempfile
from pathlib import Path

tmp = tempfile.TemporaryDirectory()
os.environ["DATABASE_PATH"] = str(Path(tmp.name) / "test.db")
os.environ["VOICE_STORAGE_PATH"] = str(Path(tmp.name) / "voices")

from fastapi.testclient import TestClient
from app.main import app
from app.services.reading import compare_reading


def test_health_login_dashboard_and_rag():
    with TestClient(app) as client:
        health = client.get("/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        login = client.post("/api/auth/login", json={"email": "demo@lingua.local", "password": "demo123"})
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        dashboard = client.get("/api/dashboard", headers=headers)
        assert dashboard.status_code == 200
        assert len(dashboard.json()["progress"]) == 2
        assert len(dashboard.json()["skills"]) == 12
        assert dashboard.json()["plan"]["English"]["id"] == "en-a0-01"

        reading = client.get("/api/reading/passages", headers=headers)
        assert reading.status_code == 200
        assert reading.json()["days"] == 5
        assert len(reading.json()["passages"]) == 5

        answer = client.post("/api/tutor/respond", headers=headers, json={
            "language": "English", "level": "A0", "message": "Как произносить TH sound?"
        })
        assert answer.status_code == 200
        assert answer.json()["sources"]
        assert answer.json()["attempt_limit"] == 2


def test_balanced_learning_loop_and_idempotency():
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email": "demo@lingua.local", "password": "demo123"})
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        plan = client.get("/api/learning/plan", headers=headers)
        assert plan.status_code == 200
        assert plan.json()["allocation"] == {"English": 70, "Spanish": 30}
        assert len(plan.json()["week"]) == 7

        today = client.get("/api/learning/today?language=English", headers=headers)
        assert today.status_code == 200
        assert len(today.json()["steps"]) == 10

        payload = {
            "lesson_id": "en-a0-01", "language": "English", "minutes": 20,
            "practiced_skills": ["speaking", "listening", "reading", "writing", "vocabulary", "pronunciation"],
        }
        first = client.post("/api/learning/complete", headers=headers, json=payload)
        second = client.post("/api/learning/complete", headers=headers, json=payload)
        assert first.status_code == 200 and first.json()["xp_added"] == 20
        assert second.status_code == 200 and second.json()["already_completed"] is True

        reflection = client.post("/api/reflections", headers=headers, json={
            "language": "English", "lesson_id": "en-a0-01", "confidence": 4,
            "learned": "I can introduce myself", "difficult": "TH sound",
        })
        assert reflection.status_code == 200 and reflection.json()["saved"] is True

        mistake = client.post("/api/exercises/submit", headers=headers, json={
            "language": "English", "answer": "I tink", "attempt": 2,
        })
        assert mistake.status_code == 200 and mistake.json()["review_in_days"] == 2
        reviews = client.get("/api/reviews?language=English", headers=headers)
        assert reviews.status_code == 200 and len(reviews.json()) == 1


def test_invalid_login_and_language_validation():
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"email": "x@y.z", "password": "wrong12"}).status_code == 401
        login = client.post("/api/auth/login", json={"email": "demo@lingua.local", "password": "demo123"})
        headers = {"Authorization": f"Bearer {login.json()['token']}"}
        bad = client.post("/api/tutor/respond", headers=headers, json={"language": "French", "level": "A0", "message": "Bonjour"})
        assert bad.status_code == 422


def test_reading_comparison_is_deterministic():
    exact = compare_reading("I am Dmitry.", "I am Dmitry")
    assert exact["accuracy"] == 100
    assert exact["issues"] == []

    changed = compare_reading("I am a doctor.", "I am doctor")
    assert changed["accuracy"] == 75
    assert changed["focus_words"] == ["a"]


def test_deployed_configuration_rejects_demo():
    import pytest
    from app.settings import Settings, DEMO_OWNER_PASSWORD

    config = dict(app_env="production", owner_email="qa@example.invalid",
                  secret_key="s" * 40, owner_password="x" * 24)
    assert not Settings(**config).local
    with pytest.raises(ValueError):
        Settings(**{**config, "owner_password": DEMO_OWNER_PASSWORD})
    with pytest.raises(ValueError):
        Settings(**{**config, "secret_key": ""})


def test_voice_limit_and_private_playback():
    from app.settings import settings

    with TestClient(app) as client:
        auth = client.post("/api/auth/login", json={"email": settings.owner_email, "password": settings.owner_password})
        headers = {"Authorization": "Bearer " + auth.json()["token"]}
        url = "/api/voice?language=English"
        for content, mime, status in [(b"", "audio/webm", 422), (b"text", "text/html", 415),
                                      (bytes(10 * 1024 * 1024 + 1), "audio/webm", 413)]:
            assert client.post(url, headers=headers, files={"audio": ("input", content, mime)}).status_code == status
        saved = client.post(url, headers=headers, files={"audio": ("input", b"sample", "audio/webm; codecs=opus")})
        assert saved.status_code == 200
        path = "/api/voice/" + str(saved.json()["id"])
        assert client.get(path + "/file").status_code == 401
        result = client.get(path + "/file", headers=headers)
        assert result.headers["cache-control"] == "no-store"
        assert result.headers["x-content-type-options"] == "nosniff"
        assert client.delete(path, headers=headers).is_success
        assert client.get(path + "/file", headers=headers).status_code == 404


def test_reading_failures_are_distinct_and_private(monkeypatch, caplog):
    import httpx
    from unittest.mock import AsyncMock

    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"email": "demo@lingua.local", "password": "demo123"})
        headers = {"Authorization": f"Bearer {login.json()['token']}"}
        for failure, status in [(httpx.ReadTimeout("private-marker"), 502),
                                (ValueError("private-marker"), 502),
                                (RuntimeError("private-marker"), 503)]:
            for name in ("reference_audio", "transcribe"):
                monkeypatch.setattr(f"app.main.{name}", AsyncMock(side_effect=failure))
            audio = client.get("/api/reading/reference/sprint-01", headers=headers)
            analysis = client.post(
                "/api/reading/analyze", headers=headers, data={"passage_id": "sprint-01"},
                files={"audio": ("sample.webm", b"synthetic", "audio/webm")},
            )
            for response in (audio, analysis):
                assert response.status_code == status
                assert "private-marker" not in response.text
            assert "private-marker" not in caplog.text


def test_recording_rollback_and_retry(monkeypatch):
    from app.settings import settings
    from app.db import connection

    with TestClient(app) as client:
        auth = client.post("/api/auth/login", json={"email": settings.owner_email, "password": settings.owner_password})
        headers = {"Authorization": "Bearer " + auth.json()["token"]}

        def upload():
            return client.post("/api/voice?language=English", headers=headers,
                               files={"audio": ("input", b"sample", "audio/webm")})

        before = set(settings.voice_path.iterdir())
        with connection() as db:
            db.execute("CREATE TRIGGER fail_upload BEFORE INSERT ON voice_records BEGIN SELECT RAISE(ABORT, 'test'); END")
        try:
            assert upload().status_code == 503
            assert set(settings.voice_path.iterdir()) == before
        finally:
            with connection() as db:
                db.execute("DROP TRIGGER fail_upload")
        item = upload().json()
        url = f"/api/voice/{item['id']}"
        path = settings.voice_path / item["filename"]
        with monkeypatch.context() as patch:
            def blocked(*args, **kwargs):
                raise PermissionError("test")
            patch.setattr(Path, "unlink", blocked)
            assert client.delete(url, headers=headers).status_code == 503
        assert path.is_file()
        assert client.get(url + "/file", headers=headers).status_code == 200
        assert client.delete(url, headers=headers).status_code == 200
        assert not path.exists()
        missing = upload().json()
        (settings.voice_path / missing["filename"]).unlink()
        url = f"/api/voice/{missing['id']}"
        assert client.get(url + "/file", headers=headers).status_code == 404
        assert client.delete(url, headers=headers).status_code == 200


def test_reading_does_not_send_original_filename(monkeypatch, caplog):
    from unittest.mock import AsyncMock
    from app.settings import settings

    transcription = AsyncMock(return_value="Synthetic speech")
    monkeypatch.setattr("app.main.transcribe", transcription)
    with TestClient(app) as client:
        auth = client.post("/api/auth/login", json={"email": settings.owner_email, "password": settings.owner_password})
        response = client.post(
            "/api/reading/analyze", headers={"Authorization": "Bearer " + auth.json()["token"]},
            data={"passage_id": "sprint-01"},
            files={"audio": ("private-marker.wav", b"synthetic", "audio/webm; codecs=opus")},
        )
        assert response.status_code == 200
        transcription.assert_awaited_once()
        assert transcription.await_args.args[:3] == (b"synthetic", "reading.webm", "audio/webm")
        assert "private-marker" not in response.text + caplog.text


def test_voice_isolation_between_two_authenticated_accounts():
    from app.db import connection
    from app.settings import settings

    with TestClient(app) as client:
        auth = client.post("/api/auth/login", json={"email": settings.owner_email, "password": settings.owner_password})
        owner = {"Authorization": "Bearer " + auth.json()["token"]}
        with connection() as db:
            user = db.execute(
                "INSERT INTO users(email,password_hash,role,created_at) VALUES(?,?,?,datetime('now'))",
                ("second@example.invalid", "disabled", "student"),
            )
            db.execute("INSERT INTO tokens(token,user_id,created_at) VALUES(?,?,datetime('now'))",
                       ("second-synthetic", user.lastrowid))
        other = {"Authorization": "Bearer second-synthetic"}
        assert client.get("/api/voice", headers=other).json() == []
        upload = client.post("/api/voice?language=English", headers=owner,
                             files={"audio": ("sample.webm", b"fixture", "audio/webm")})
        assert upload.status_code == 200
        path = "/api/voice/" + str(upload.json()["id"])
        file = settings.voice_path / upload.json()["filename"]
        assert client.get("/api/voice", headers=other).json() == []
        assert client.get(path + "/file", headers=other).status_code == 404
        assert client.delete(path, headers=other).status_code == 404
        assert client.get(path + "/file", headers=owner).content == b"fixture"
        assert client.delete(path, headers=owner).status_code == 200
        assert not file.exists()
        assert client.delete(path, headers=owner).status_code == 404
