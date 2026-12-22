from fastapi.testclient import TestClient

from app.main import app


def _unlock(client: TestClient) -> None:
    setup = client.post("/api/setup", json={"password": "password1", "app_key": "demo-key", "app_secret": "demo-secret"})
    if setup.status_code == 200:
        return
    login = client.post("/api/login", json={"password": "password1"})
    assert login.status_code == 200, setup.text


def test_recents_cap_delete_and_clear():
    client = TestClient(app)
    _unlock(client)
    client.post("/api/recents/clear")

    for i in range(55):
        res = client.post("/api/recents", json={"path": f"/dir-{i}", "name": f"dir-{i}", "isdir": True})
        assert res.status_code == 200

    listed = client.get("/api/recents").json()["items"]
    assert len(listed) == 50
    assert listed[0]["path"] == "/dir-54"
    assert listed[-1]["path"] == "/dir-5"
    assert all(item["path"] != "/dir-0" for item in listed)

    deleted = client.post("/api/recents/delete", json={"path": "/dir-54"})
    assert deleted.status_code == 200
    after_delete = client.get("/api/recents").json()["items"]
    assert len(after_delete) == 49
    assert all(item["path"] != "/dir-54" for item in after_delete)

    cleared = client.post("/api/recents/clear")
    assert cleared.status_code == 200
    assert cleared.json()["removed"] == 49
    assert client.get("/api/recents").json()["items"] == []
