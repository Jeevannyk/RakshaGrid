from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_client(tmp_path, map_bytes=None):
    map_file = tmp_path / "fake.pmtiles"
    if map_bytes is not None:
        map_file.write_bytes(map_bytes)
    settings = Settings(db_path=tmp_path / "t.db", map_file=map_file)
    return TestClient(create_app(settings))


def test_map_served_in_byte_ranges(tmp_path):
    data = bytes(range(256)) * 40                    # 10,240 bytes standing in for a huge .pmtiles
    with make_client(tmp_path, data) as c:
        r = c.get("/tiles/india.pmtiles", headers={"Range": "bytes=100-199"})
        assert r.status_code == 206
        assert r.content == data[100:200]
        assert r.headers["content-range"] == f"bytes 100-199/{len(data)}"
        # the browser first asks for the header block at the very start
        assert c.get("/tiles/india.pmtiles", headers={"Range": "bytes=0-15"}).content == data[:16]


def test_missing_map_is_a_clear_404_not_a_crash(tmp_path):
    with make_client(tmp_path) as c:
        assert c.get("/tiles/india.pmtiles").status_code == 404
        assert c.get("/api/map/info").json() == {"available": False, "size_mb": None}
