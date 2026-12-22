from pathlib import Path
import csv
import io

import pytest

import numpy as np
import rasterio
from rasterio.transform import from_origin

from mosaic_core import build_mosaic, build_url, create_preview, download_orthophoto, normalize_tasks, parse_project_slug, safe_id, write_task_report


def test_normalize_list_of_task_records():
    records = normalize_tasks({"results": [{"id": 12, "state": "IMAGE_PROCESSING_FINISHED"}, {"task_id": "13", "status": "PROCESSING"}]})
    assert records[0]["task_id"] == "12"
    assert records[0]["status"] == "IMAGE_PROCESSING_FINISHED"
    assert records[1]["task_id"] == "13"


def test_normalize_mapping_of_task_states():
    records = normalize_tasks({"101": "IMAGE_PROCESSING_FINISHED", "102": "PROCESSING"})
    assert [(r["task_id"], r["status"]) for r in records] == [("101", "IMAGE_PROCESSING_FINISHED"), ("102", "PROCESSING")]


def test_nested_task_id_and_status():
    records = normalize_tasks([{"task": {"id": 77}, "status": {"state": "DONE"}}])
    assert records[0]["task_id"] == "77"
    assert records[0]["status"] == "DONE"


def test_url_join():
    assert build_url("https://example.org/", "/tasks/states/{project_id}", project_id=123) == "https://example.org/tasks/states/123"


def test_safe_id():
    assert "/" not in safe_id("../../abc 12")
    assert safe_id("abc 12") == "abc_12"


def test_build_mosaic_and_preview(tmp_path: Path):
    first = tmp_path / "first.tif"
    second = tmp_path / "second.tif"
    profile = {
        "driver": "GTiff", "height": 2, "width": 2, "count": 3,
        "dtype": "uint8", "crs": "EPSG:3857", "transform": from_origin(0, 2, 1, 1),
    }
    with rasterio.open(first, "w", **profile) as dst:
        dst.write(np.full((3, 2, 2), 40, dtype=np.uint8))
    profile["transform"] = from_origin(2, 2, 1, 1)
    with rasterio.open(second, "w", **profile) as dst:
        dst.write(np.full((3, 2, 2), 180, dtype=np.uint8))

    mosaic = tmp_path / "mosaic.tif"
    summary = build_mosaic([first, second], mosaic)
    assert summary["width"] == 4
    assert summary["height"] == 2
    assert summary["source_count"] == 2
    with rasterio.open(mosaic) as src:
        assert src.crs.to_string() == "EPSG:3857"
        assert src.read(1).shape == (2, 4)

    preview = create_preview(mosaic, tmp_path / "preview.png")
    assert preview.is_file()
    assert preview.stat().st_size > 0



def test_parse_project_slug_from_drone_tm_url():
    assert parse_project_slug("https://drone.hotosm.org/projects/duut-tasi-50m-metinaro") == "duut-tasi-50m-metinaro"


def test_parse_project_slug_rejects_api_or_unrelated_url():
    import pytest
    from mosaic_core import DroneTMError

    with pytest.raises(DroneTMError):
        parse_project_slug("https://example.org/projects/duut-tasi-50m-metinaro")



def test_resolve_project_uuid_uses_project_detail_endpoint(monkeypatch):
    from mosaic_core import resolve_project_uuid

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"id": "a8c7c6f0-6a4b-4f39-9db6-8f74e76e8c55"}

    class FakeSession:
        def get(self, url, timeout):
            assert url == "https://api.drone.hotosm.org/projects/duut-tasi-50m-metinaro"
            assert timeout == 30
            return FakeResponse()

    monkeypatch.setattr("mosaic_core.make_session", lambda token="": FakeSession())
    assert resolve_project_uuid(
        "https://api.drone.hotosm.org",
        "duut-tasi-50m-metinaro",
        token="test-token",
        timeout=30,
    ) == "a8c7c6f0-6a4b-4f39-9db6-8f74e76e8c55"



def _tiny_geotiff_bytes():
    from rasterio.io import MemoryFile

    profile = {
        "driver": "GTiff", "height": 2, "width": 2, "count": 1,
        "dtype": "uint8", "crs": "EPSG:3857", "transform": from_origin(0, 2, 1, 1),
    }
    with MemoryFile() as memory:
        with memory.open(**profile) as dst:
            dst.write(np.full((1, 2, 2), 7, dtype=np.uint8))
        return memory.read()


def test_download_reuses_valid_cached_geotiff_without_network(tmp_path, monkeypatch):
    import mosaic_core

    cached = tmp_path / "task_cached.tif"
    cached.write_bytes(_tiny_geotiff_bytes())

    def unexpected_network(*args, **kwargs):
        raise AssertionError("Valid cached GeoTIFF should not trigger a network request")

    monkeypatch.setattr(mosaic_core, "make_session", unexpected_network)
    ok, message = download_orthophoto(
        "https://api.drone.hotosm.org", "project-id", "task-id",
        "/projects/odm/export/{project_id}/{task_id}/orthophoto/",
        cached, timeout=1,
    )
    assert ok is True
    assert message == "Reused cached GeoTIFF"


def test_previously_failed_download_can_succeed_on_next_run(tmp_path, monkeypatch):
    import requests
    import mosaic_core

    destination = tmp_path / "task_retry.tif"
    raster_bytes = _tiny_geotiff_bytes()

    class FailedResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            response = requests.Response()
            response.status_code = 503
            raise requests.HTTPError("503 Service Unavailable", response=response)

    class SuccessfulResponse:
        headers = {"content-type": "image/tiff"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self):
            return None

        def iter_content(self, chunk_size):
            yield raster_bytes

    class FakeSession:
        def __init__(self, response):
            self.response = response

        def get(self, *args, **kwargs):
            return self.response

    monkeypatch.setattr(mosaic_core, "make_session", lambda token="": FakeSession(FailedResponse()))
    ok, message = download_orthophoto(
        "https://api.drone.hotosm.org", "project-id", "task-id",
        "/projects/odm/export/{project_id}/{task_id}/orthophoto/",
        destination, timeout=1, attempts=1,
    )
    assert ok is False
    assert not destination.exists()

    monkeypatch.setattr(mosaic_core, "make_session", lambda token="": FakeSession(SuccessfulResponse()))
    ok, message = download_orthophoto(
        "https://api.drone.hotosm.org", "project-id", "task-id",
        "/projects/odm/export/{project_id}/{task_id}/orthophoto/",
        destination, timeout=1, attempts=1,
    )
    assert ok is True
    assert message.startswith("Downloaded")
    assert destination.exists()
    assert mosaic_core.is_valid_raster(destination)


def test_task_report_includes_download_result(tmp_path):
    report = tmp_path / "task_report.csv"
    write_task_report([{
        "task_id": "task-1", "status": "IMAGE_PROCESSING_FINISHED",
        "selected": True, "result": "REUSED", "download_ok": True,
        "message": "Reused cached GeoTIFF", "file_path": "task-1.tif",
    }], report)

    with report.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["result"] == "REUSED"
    assert rows[0]["download_ok"] == "True"


def _write_tif(path, colour, left=0.0, size=64, res=1.0, crs="EPSG:32751", alpha=True):
    data = np.empty((3 + alpha, size, size), dtype=np.uint8)
    data[:3] = np.array(colour, dtype=np.uint8)[:, None, None]
    if alpha:
        data[3] = 255
    with rasterio.open(path, "w", driver="GTiff", width=size, height=size, count=3 + alpha, dtype="uint8", crs=crs,
                       transform=from_origin(700000 + left, 9050000, res, res), photometric="RGB",
                       **({"alpha": "YES"} if alpha else {})) as dst:
        dst.write(data)
    return path


def test_overlap_keeps_whole_pixels_and_mixed_band_counts_combine(tmp_path):
    top = _write_tif(tmp_path / "a.tif", (0, 120, 0))
    below = _write_tif(tmp_path / "b.tif", (200, 50, 90), left=32, alpha=False)
    build_mosaic([top, below], tmp_path / "m.tif")
    with rasterio.open(tmp_path / "m.tif") as src:
        assert src.read()[:, 10, 40].tolist() == [0, 120, 0, 255]
        assert src.read()[:, 10, 80].tolist() == [200, 50, 90, 255]
        assert src.tags(ns="IMAGE_STRUCTURE").get("LAYOUT") == "COG"


def test_mosaic_position_is_exact_across_blocks_and_resolutions(tmp_path):
    # Each pixel stores its own column, so a shift or a seam between 2048-pixel blocks changes the value.
    for name, left, res in (("a.tif", 0, 0.05), ("b.tif", 150.0, 0.06)):
        columns = 700000 + left + (np.arange(3000) + 0.5) * res
        data = np.broadcast_to(np.round((columns - 700000) * 100).astype(np.uint16), (3, 200, 3000))
        with rasterio.open(tmp_path / name, "w", driver="GTiff", width=3000, height=200, count=3, dtype="uint16",
                           crs="EPSG:32751", transform=from_origin(700000 + left, 9050000, res, res)) as dst:
            dst.write(data)
    build_mosaic([tmp_path / "a.tif", tmp_path / "b.tif"], tmp_path / "m.tif")
    with rasterio.open(tmp_path / "m.tif") as src:
        row = src.read(1)[50]
        expected = (np.arange(src.width) + 0.5) * src.res[0] * 100
        assert np.abs(row - expected)[row > 0].max() <= 3.6  # half of the coarsest pixel, plus rounding
        assert (row > 0).mean() > 0.99


def test_neighbour_in_another_projection_lands_beside_it(tmp_path):
    from rasterio.warp import transform_bounds
    first = _write_tif(tmp_path / "a.tif", (10, 20, 30))
    second = _write_tif(tmp_path / "b.tif", (90, 80, 70), left=64)
    other = _write_tif(tmp_path / "c.tif", (1, 2, 3))
    west, _, _, north = transform_bounds("EPSG:32751", "EPSG:3857", 700128, 9049936, 700192, 9050000)
    with rasterio.open(other, "r+") as dst:
        dst.crs, dst.transform = "EPSG:3857", from_origin(west, north, 1, 1)
    summary = build_mosaic([other, first, second], tmp_path / "m.tif")
    assert summary["crs"] == "EPSG:32751"
    with rasterio.open(tmp_path / "m.tif") as src:
        assert next(src.sample([(700160, 9049970)]))[:3].tolist() == [1, 2, 3]


def test_cut_off_file_is_reported_not_fatal(tmp_path):
    good = _write_tif(tmp_path / "good.tif", (9, 9, 9))
    cut = tmp_path / "cut.tif"
    cut.write_bytes(good.read_bytes()[:6000])
    summary = build_mosaic([good, cut], tmp_path / "m.tif")
    assert summary["skipped"] == ["cut.tif"] and summary["source_count"] == 1


def test_cancel_keeps_previous_mosaic(tmp_path):
    import threading
    from mosaic_core import Cancelled
    source, mosaic, cancel = _write_tif(tmp_path / "a.tif", (9, 9, 9)), tmp_path / "m.tif", threading.Event()
    mosaic.write_bytes(b"previous")
    cancel.set()
    with pytest.raises(Cancelled):
        build_mosaic([source], mosaic, cancel=cancel)
    assert mosaic.read_bytes() == b"previous" and not list(tmp_path.glob("*.part.tif"))


def test_missing_orthophoto_is_asked_for_once(tmp_path, server):
    assert download_orthophoto(server.url, "p", "t", "/{task_id}", tmp_path / "t.tif") == (False, "Not on DroneTM yet")
    assert server.hits == ["/t"]


def test_download_again_replaces_only_with_a_valid_file(tmp_path, server):
    saved = _write_tif(tmp_path / "t.tif", (1, 1, 1))
    before = saved.read_bytes()
    server.replies["/t"] = (200, "image/tiff", before[:6000])
    ok, _ = download_orthophoto(server.url, "p", "t", "/{task_id}", saved, force=True, attempts=1)
    assert not ok and saved.read_bytes() == before
    newer = _write_tif(tmp_path / "new.tif", (2, 2, 2)).read_bytes()
    server.replies["/t"] = (200, "image/tiff", newer)
    ok, _ = download_orthophoto(server.url, "p", "t", "/{task_id}", saved, force=True)
    assert ok and saved.read_bytes() == newer


def test_project_loads_numbers_then_works_offline(tmp_path, server, monkeypatch):
    import json
    import mosaic_core
    server.replies["/projects/demo"] = (200, "application/json", json.dumps(
        {"id": "u-1", "name": "Demo", "tasks": [{"id": "a", "project_task_index": 2}, {"id": "b", "project_task_index": 1}]}).encode())
    server.replies["/states/u-1"] = (200, "application/json", b'[{"task_id": "a", "state": "UNLOCKED"}, {"task_id": "b", "state": "LOCKED"}]')
    online = mosaic_core.load_project(server.url, "demo", "/states/{project_id}", tmp_path)
    assert [(t["task_id"], t["number"]) for t in online["tasks"]] == [("b", 1), ("a", 2)] and not online["offline"]

    def no_network(*args, **kwargs):
        raise mosaic_core.DroneTMOffline("no network")
    monkeypatch.setattr(mosaic_core, "fetch_project", no_network)
    assert mosaic_core.load_project(server.url, "demo", "/states/{project_id}", tmp_path) == {**online, "offline": True}
    with pytest.raises(mosaic_core.DroneTMOffline):
        mosaic_core.load_project(server.url, "demo", "/states/{project_id}", tmp_path / "never-opened")
