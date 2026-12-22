import json
import os
import time

import pytest

tk = pytest.importorskip("tkinter")

import gui_app
import mosaic_core
from tests.test_core import _write_tif


def test_load_download_build(tmp_path, server, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gui_app.messagebox, "showerror", lambda _title, message: pytest.fail(message))
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"no display: {exc}")
    tasks = [("t1", "IMAGE_PROCESSING_FINISHED"), ("t2", "IMAGE_PROCESSING_FINISHED"), ("t3", "IMAGE_PROCESSING_FINISHED"), ("t4", "LOCKED")]
    server.replies["/projects/demo"] = (200, "application/json", json.dumps(
        {"id": "u", "name": "Demo project", "tasks": [{"id": t, "project_task_index": i} for i, (t, _) in enumerate(tasks, 1)]}).encode())
    server.replies["/tasks/states/u"] = (200, "application/json", json.dumps([{"task_id": t, "state": s} for t, s in tasks]).encode())
    for index, task in enumerate(("t1", "t2")):
        source = _write_tif(tmp_path / f"source{index}.tif", (40, 120 + 60 * index, 90), left=index * 60)
        server.replies[f"/projects/odm/export/u/{task}/orthophoto/"] = (200, "image/tiff", source.read_bytes())

    app = gui_app.DesktopApp(root)

    def finish():
        deadline = time.monotonic() + 60
        while app.busy:
            assert time.monotonic() < deadline, "the job did not finish"
            root.update()
            time.sleep(0.01)
        root.update()

    try:
        app.api_var.set(server.url)
        app.project_var.set("https://drone.hotosm.org/projects/demo")
        app.load_tasks()
        finish()
        assert app.table.set("t1", "task") == "Task 1" and app.ticked == {"t1", "t2", "t3"}

        app.download_selected()
        finish()
        assert set(app.saved) == {"t1", "t2"}
        assert app.table.set("t3", "local") == "Not on DroneTM yet"

        app._toggle("t2")  # an unticked task stays out of the mosaic
        app.build_local_mosaic()
        finish()
        report = mosaic_core.read_task_report(app.project_dir / "task_report.csv")
        assert [report[t]["in_mosaic"] for t in ("t1", "t2", "t3")] == ["True", "False", "False"]
        assert report["t3"]["result"] == "FAILED" and report["t3"]["message"] == "Not on DroneTM yet"
        assert app.preview_image is not None

        if os.environ.get("GUI_SCREENSHOT"):
            from PIL import ImageGrab
            root.attributes("-topmost", True)
            root.update()
            time.sleep(0.5)
            root.update()
            ImageGrab.grab().save(os.environ["GUI_SCREENSHOT"])

        app.project_var.set("https://drone.hotosm.org/projects/another")
        assert str(app.mosaic_button["state"]) == "disabled"
    finally:
        root.destroy()
