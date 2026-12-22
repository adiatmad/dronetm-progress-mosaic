from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import font as tkfont, messagebox, ttk

from PIL import Image, ImageTk

from mosaic_core import (
    Cancelled, DroneTMError, build_mosaic, create_preview, download_many,
    is_completed, is_valid_raster, load_project, orthophoto_path, parse_project_slug,
    read_task_report, safe_id, write_task_report,
)

DEFAULT_API_URL = "https://api.drone.hotosm.org"
EXAMPLE_URL = "https://drone.hotosm.org/projects/your-project-name"
TASKS_TEMPLATE = "/tasks/states/{project_id}"
PHOTO_TEMPLATE = "/projects/odm/export/{project_id}/{task_id}/orthophoto/"
SETTINGS_PATH = Path("data") / "last_project.json"

STATUS_LABELS = {
    "UNLOCKED": "Not started",
    "AWAITING_APPROVAL": "Waiting for approval",
    "LOCKED": "Assigned to a pilot",
    "FULLY_FLOWN": "Flown, not uploaded",
    "HAS_IMAGERY": "Images uploaded",
    "READY_FOR_PROCESSING": "Waiting for processing",
    "HAS_ISSUES": "Has issues",
    "IMAGE_PROCESSING_STARTED": "Processing",
    "IMAGE_PROCESSING_FAILED": "Processing failed",
    "IMAGE_PROCESSING_FINISHED": "Finished",
}
BACKGROUND, SURFACE, INK, MUTED, LINE = "#F3F5F7", "#FFFFFF", "#1C2B36", "#566573", "#C9D1D8"
ACCENT, ACCENT_DARK, GOOD, BAD, SELECTED = "#17607A", "#0F475B", "#1E6B3A", "#A32020", "#E3EFF3"


def size_text(size: float) -> str:
    return f"{size / 1e9:.1f} GB" if size >= 1e9 else f"{size / 1e6:.0f} MB"


def open_path(path: Path) -> None:
    if hasattr(os, "startfile"):
        os.startfile(str(path.resolve()))  # Windows native opener
    else:
        webbrowser.open(path.resolve().as_uri())


class DesktopApp:
    """Native Tkinter front end; it does not start a local web server."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("DroneTM Progress Mosaic")
        root.configure(background=BACKGROUND)
        root.report_callback_exception = lambda _kind, exc, _trace: self._show_error(str(exc))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.busy = False
        self.closing = False
        self.slug = ""
        self.project: dict = {}
        self.project_dir: Path | None = None
        self.saved: dict[str, tuple[int, float]] = {}  # task_id -> size, modified time
        self.outcomes: dict[str, dict] = {}
        self.ticked: set[str] = set()
        self.preview_image = None

        self._style()
        self.project_var = tk.StringVar(value=self._last_project())
        self.api_var = tk.StringVar(value=DEFAULT_API_URL)
        self.token_var = tk.StringVar()
        self.timeout_var = tk.StringVar(value="90")
        self.again_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar(value="Paste a project link and press Load tasks.")
        self._build_footer()
        self._build_project_step()
        self._build_body()
        self.project_var.trace_add("write", lambda *_: self._refresh())
        self._refresh()
        self._log("Everything stays on this computer. Nothing is uploaded to OpenAerialMap.")

        root.update_idletasks()
        width = min(max(root.winfo_reqwidth(), self._em(80)), root.winfo_screenwidth() - 40)
        height = min(max(root.winfo_reqheight(), self._em(50)), root.winfo_screenheight() - 90)
        root.geometry(f"{width}x{height}")
        root.minsize(min(width, self._em(64)), min(height, self._em(38)))

    # ---- layout -------------------------------------------------------------

    def _em(self, count: float) -> int:
        """Sizes follow the font, so the window also fits at 125% or 150% Windows scaling."""
        return int(count * self.unit)

    def _style(self) -> None:
        families = set(tkfont.families())
        family = "Segoe UI" if "Segoe UI" in families else tkfont.nametofont("TkDefaultFont").actual("family")
        for name in ("TkDefaultFont", "TkTextFont", "TkHeadingFont", "TkMenuFont"):
            tkfont.nametofont(name).configure(family=family, size=10)
        self.unit = tkfont.nametofont("TkDefaultFont").measure("0") * 1.6
        self.bold = tkfont.Font(family=family, size=12, weight="bold")
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", background=BACKGROUND, foreground=INK, bordercolor=LINE, lightcolor=SURFACE,
                        darkcolor=LINE, troughcolor="#DDE3E8", focuscolor=ACCENT)
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("Step.TLabel", font=self.bold)
        style.configure("TEntry", fieldbackground=SURFACE, padding=6)
        style.configure("TButton", padding=(12, 7), background=SURFACE)
        style.map("TButton", background=[("disabled", BACKGROUND), ("active", SELECTED)], foreground=[("disabled", "#7D8A95")])
        style.configure("Primary.TButton", background=ACCENT, foreground=SURFACE, bordercolor=ACCENT, lightcolor=ACCENT, darkcolor=ACCENT)
        style.map("Primary.TButton", background=[("disabled", "#DDE3E8"), ("active", ACCENT_DARK)],
                  foreground=[("disabled", "#66737E")], bordercolor=[("disabled", LINE)],
                  lightcolor=[("disabled", "#DDE3E8")], darkcolor=[("disabled", "#DDE3E8")])
        style.configure("Link.TButton", padding=(4, 4), background=BACKGROUND, foreground=ACCENT, relief="flat", borderwidth=0)
        style.map("Link.TButton", background=[("active", SELECTED)])
        style.configure("TCheckbutton", background=BACKGROUND, indicatorsize=int(self.unit * 1.1))
        style.map("TCheckbutton", background=[("active", BACKGROUND)])
        style.configure("Treeview", background=SURFACE, fieldbackground=SURFACE, foreground=INK, borderwidth=0,
                        rowheight=int(tkfont.nametofont("TkDefaultFont").metrics("linespace") * 1.7))
        style.map("Treeview", background=[("selected", SELECTED)], foreground=[("selected", INK)])
        style.configure("Treeview.Heading", background=BACKGROUND, foreground=MUTED, padding=(6, 6), relief="flat")
        style.configure("Horizontal.TProgressbar", background=ACCENT, bordercolor=LINE, lightcolor=ACCENT, darkcolor=ACCENT)

    def _build_project_step(self) -> None:
        frame = ttk.Frame(self.root, padding=(16, 14, 16, 6))
        frame.pack(side="top", fill="x")
        frame.columnconfigure(0, weight=1)
        ttk.Label(frame, text="1. Choose a DroneTM project", style="Step.TLabel").grid(row=0, column=0, sticky="w")
        self.advanced_button = ttk.Button(frame, text="Show advanced settings", style="Link.TButton", command=self._toggle_advanced)
        self.advanced_button.grid(row=0, column=1, sticky="e")
        entry = ttk.Entry(frame, textvariable=self.project_var)
        entry.grid(row=1, column=0, sticky="ew", pady=(6, 2), padx=(0, 8))
        entry.bind("<Return>", lambda _event: self.load_tasks())
        entry.focus_set()
        self.load_button = ttk.Button(frame, text="Load tasks", command=self.load_tasks)
        self.load_button.grid(row=1, column=1, sticky="ew", pady=(6, 2))
        self.project_label = ttk.Label(frame, style="Muted.TLabel")
        self.project_label.grid(row=2, column=0, columnspan=2, sticky="w")
        self.advanced = ttk.Frame(frame, padding=(0, 8, 0, 0))
        for column, (label, variable, hidden) in enumerate((
                ("API address", self.api_var, ""), ("Access token (only for private projects)", self.token_var, "*"),
                ("Wait for a reply (seconds)", self.timeout_var, ""))):
            self.advanced.columnconfigure(column, weight=1)
            ttk.Label(self.advanced, text=label).grid(row=0, column=column, sticky="w")
            ttk.Entry(self.advanced, textvariable=variable, show=hidden).grid(row=1, column=column, sticky="ew", padx=(0, 8), pady=(2, 0))

    def _toggle_advanced(self) -> None:
        shown = bool(self.advanced.winfo_manager())
        if shown:
            self.advanced.grid_remove()
        else:
            self.advanced.grid(row=3, column=0, columnspan=2, sticky="ew")
        self.advanced_button.configure(text="Show advanced settings" if shown else "Hide advanced settings")

    def _build_body(self) -> None:
        body = ttk.Frame(self.root, padding=(16, 8, 16, 8))
        body.pack(side="top", fill="both", expand=True)
        body.columnconfigure(0, weight=3, uniform="body")
        body.columnconfigure(1, weight=2, uniform="body")
        body.rowconfigure(1, weight=1)

        ttk.Label(body, text="2. Download orthophotos", style="Step.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 6))
        table = tk.Frame(body, background=SURFACE, highlightbackground=LINE, highlightthickness=1)
        table.grid(row=1, column=0, sticky="nsew", padx=(0, 16))
        self.table = ttk.Treeview(table, columns=("tick", "task", "status", "local"), show="headings", selectmode="browse", height=8)
        for name, title, width, stretch in (("tick", "Use", 4, False), ("task", "Task", 9, False),
                                            ("status", "DroneTM status", 14, True), ("local", "On this computer", 18, True)):
            self.table.heading(name, text=title, anchor="w")
            self.table.column(name, width=self._em(width), minwidth=self._em(width * 0.7), stretch=stretch, anchor="w")
        self.table.tag_configure("bad", foreground=BAD)
        self.table.tag_configure("saved", foreground=GOOD)
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        self.table.bind("<ButtonRelease-1>", self._click_row)
        self.table.bind("<<TreeviewSelect>>", self._explain_row)
        self.table.bind("<space>", lambda _event: self._toggle(self.table.focus()))

        choose = ttk.Frame(body)
        choose.grid(row=2, column=0, sticky="ew", padx=(0, 16), pady=(4, 0))
        self.choose_buttons = [
            ttk.Button(choose, text=text, style="Link.TButton", command=lambda pick=pick: self._tick_where(pick))
            for text, pick in (("Tick finished", lambda t: is_completed(t["status"])), ("Tick all", lambda _t: True), ("Clear", lambda _t: False))]
        for button in self.choose_buttons:
            button.pack(side="left", padx=(0, 8))
        self.count_label = ttk.Label(choose, style="Muted.TLabel")
        self.count_label.pack(side="right")

        actions = ttk.Frame(body)
        actions.grid(row=3, column=0, sticky="ew", padx=(0, 16), pady=(6, 0))
        self.download_button = ttk.Button(actions, command=self.download_selected)
        self.download_button.pack(side="left")
        self.again_check = ttk.Checkbutton(actions, text="Download again, even if already saved", variable=self.again_var, command=self._refresh)
        self.again_check.pack(side="left", padx=12)

        ttk.Label(body, text="3. Build the mosaic", style="Step.TLabel").grid(row=0, column=1, sticky="w", pady=(0, 6))
        self.preview = tk.Label(body, background=SURFACE, foreground=MUTED, highlightbackground=LINE, highlightthickness=1,
                                justify="center")
        self.preview.grid(row=1, column=1, sticky="nsew")
        self.preview.grid_propagate(False)
        self.preview.bind("<Configure>", lambda _event: self._draw_preview())
        self.mosaic_label = ttk.Label(body, style="Muted.TLabel")
        self.mosaic_label.grid(row=2, column=1, sticky="w", pady=(4, 0))
        build = ttk.Frame(body)
        build.grid(row=3, column=1, sticky="ew", pady=(6, 0))
        self.mosaic_button = ttk.Button(build, command=self.build_local_mosaic)
        self.mosaic_button.pack(side="left")
        self.folder_button = ttk.Button(build, text="Open folder", command=self.open_project_folder)
        self.folder_button.pack(side="left", padx=8)

    def _build_footer(self) -> None:
        footer = ttk.Frame(self.root, padding=(16, 4, 16, 12))
        footer.pack(side="bottom", fill="x")
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, textvariable=self.status_var).grid(row=0, column=0, sticky="w")
        self.log_button = ttk.Button(footer, text="Show log", style="Link.TButton", command=self._toggle_log)
        self.log_button.grid(row=0, column=1, sticky="e")
        self.progress = ttk.Progressbar(footer, maximum=1.0)
        self.progress.grid(row=1, column=0, sticky="ew", padx=(0, 8))
        self.cancel_button = ttk.Button(footer, text="Cancel", command=self._request_cancel, state="disabled")
        self.cancel_button.grid(row=1, column=1, sticky="e")
        self.log = tk.Text(footer, height=8, wrap="word", state="disabled", background=SURFACE, foreground=INK,
                           relief="flat", highlightbackground=LINE, highlightthickness=1, padx=8, pady=6)

    def _toggle_log(self) -> None:
        shown = bool(self.log.winfo_manager())
        if shown:
            self.log.grid_remove()
        else:
            self.log.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.log_button.configure(text="Show log" if shown else "Hide log")

    # ---- showing state ------------------------------------------------------

    def _log(self, message: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", f"{datetime.now():%H:%M:%S}  {message.rstrip()}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _show_error(self, message: str) -> None:
        self._log("ERROR: " + message)
        messagebox.showerror("DroneTM Progress Mosaic", message)

    @staticmethod
    def _task_name(task: dict) -> str:
        return f"Task {task['number']}" if task.get("number") is not None else str(task["task_id"])[:8]

    def _row(self, task: dict) -> tuple[tuple, str]:
        task_id = task["task_id"]
        status = task["status"]
        label = STATUS_LABELS.get(status.upper(), status.replace("_", " ").capitalize()) or "Unknown (offline)"
        outcome = self.outcomes.get(task_id, {})
        failed = outcome.get("result") == "FAILED"
        if task_id in self.saved:
            size, modified = self.saved[task_id]
            local, tag = f"Saved {datetime.fromtimestamp(modified):%d %b %Y}, {size_text(size)}", "saved"
            if failed:
                local, tag = "Older copy kept. " + outcome["message"], "bad"
        elif failed:
            local, tag = outcome["message"], "bad"
        else:
            local, tag = "Not downloaded", ""
        return ("☑" if task_id in self.ticked else "☐", self._task_name(task), label, local), tag

    def _update_row(self, task: dict) -> None:
        values, tag = self._row(task)
        self.table.item(task["task_id"], values=values, tags=(tag,))

    def _tasks(self) -> list[dict]:
        return self.project.get("tasks", [])

    def _to_download(self) -> list[dict]:
        return [t for t in self._tasks() if t["task_id"] in self.ticked and (self.again_var.get() or t["task_id"] not in self.saved)]

    def _to_build(self) -> list[dict]:
        return [t for t in self._tasks() if t["task_id"] in self.ticked and t["task_id"] in self.saved]

    def _link_matches(self) -> bool:
        try:
            return bool(self.slug) and parse_project_slug(self.project_var.get()) == self.slug
        except DroneTMError:
            return False

    def _refresh(self) -> None:
        """Set every label and button from the current state; the next useful step is the highlighted one."""
        tasks, ready = self._tasks(), self._link_matches() and not self.busy
        downloads, sources = len(self._to_download()), len(self._to_build())
        untried = self.again_var.get() or any(self.outcomes.get(t["task_id"], {}).get("result") != "FAILED" for t in self._to_download())
        if not self.slug:
            self.project_label.configure(text=f"Example: {EXAMPLE_URL}")
        elif not self._link_matches():
            self.project_label.configure(text="The link changed. Press Load tasks to open that project.")
        else:
            finished = sum(is_completed(t["status"]) for t in tasks)
            text = f"{self.project['name']}: {len(tasks)} tasks, {finished} finished on DroneTM, {len(self.saved)} saved here."
            self.project_label.configure(text=text if not self.project["offline"] else
                                         f"{self.project['name']}: offline. Showing {len(tasks)} tasks saved on this computer.")
        def button(widget, enabled, primary=False):
            widget.configure(state="normal" if enabled else "disabled", style="Primary.TButton" if primary else "TButton")
        button(self.load_button, not self.busy, primary=not self._link_matches())
        button(self.download_button, ready and downloads, primary=self._link_matches() and downloads and (untried or not sources))
        button(self.mosaic_button, ready and sources, primary=self._link_matches() and sources and not (downloads and untried))
        button(self.folder_button, self.project_dir is not None and self.project_dir.is_dir())
        self.download_button.configure(text=f"Download {downloads} orthophoto{'s' * (downloads != 1)}" if downloads else "Nothing to download" if tasks else "Download")
        self.mosaic_button.configure(text=f"Build from {sources} task{'s' * (sources != 1)}" if sources else "Build mosaic")
        self.again_check.configure(state="normal" if ready else "disabled")
        for widget in self.choose_buttons:
            widget.configure(state="normal" if ready else "disabled")
        self.count_label.configure(text=f"{len(self.ticked)} of {len(tasks)} ticked" if tasks else "")

    def _click_row(self, event) -> None:
        if self.table.identify_region(event.x, event.y) == "cell":
            self._toggle(self.table.identify_row(event.y))

    def _explain_row(self, _event) -> None:
        """The column can cut off a long reason, so show it in full below."""
        if not self.busy and self.table.selection():
            task = next(t for t in self._tasks() if t["task_id"] == self.table.selection()[0])
            _use, name, status, local = self._row(task)[0]
            self.status_var.set(f"{name}: {status}. {local}")

    def _toggle(self, task_id: str) -> None:
        if task_id and not self.busy:
            self.ticked ^= {task_id}
            self._update_row(next(t for t in self._tasks() if t["task_id"] == task_id))
            self._refresh()

    def _tick_where(self, pick) -> None:
        self.ticked = {t["task_id"] for t in self._tasks() if pick(t)}
        for task in self._tasks():
            self._update_row(task)
        self._refresh()

    def _show_preview(self) -> None:
        self.preview_image = None
        path = self.project_dir / "preview.png" if self.project_dir else None
        mosaic = self.project_dir / "mosaic.tif" if self.project_dir else None
        if path and path.is_file() and mosaic.is_file():
            with Image.open(path) as image:
                image = image.convert("RGBA")
                self.preview_image = Image.alpha_composite(Image.new("RGBA", image.size, SURFACE), image).convert("RGB")
            info = mosaic.stat()
            self.mosaic_label.configure(text=f"mosaic.tif, {size_text(info.st_size)}, built {datetime.fromtimestamp(info.st_mtime):%d %b %Y %H:%M}")
        else:
            self.mosaic_label.configure(text="")
        self._draw_preview()

    def _draw_preview(self) -> None:
        if self.preview_image is None:
            self.preview.configure(image="", text="The mosaic preview\nappears here.")
            return
        image = self.preview_image.copy()
        image.thumbnail((max(50, self.preview.winfo_width() - 12), max(50, self.preview.winfo_height() - 12)))
        self.preview_photo = ImageTk.PhotoImage(image)  # Tk needs the reference kept
        self.preview.configure(image=self.preview_photo, text="")

    # ---- background work ----------------------------------------------------

    def _start_job(self, label: str, function) -> None:
        if self.busy:
            return
        self.busy = True
        self.cancel.clear()
        self.status_var.set(label)
        self._log(label)
        self.progress.configure(mode="indeterminate")
        self.progress.start(15)
        self.cancel_button.configure(state="normal")
        self._refresh()

        def run():
            try:
                self.events.put(("done", function()))
            except Cancelled as exc:
                self.events.put(("done", str(exc)))
            except Exception as exc:
                self.events.put(("error", str(exc)))
        threading.Thread(target=run, daemon=True).start()
        self.root.after(100, self._poll_events)

    def _poll_events(self) -> None:
        while self.busy:
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                self.root.after(100, self._poll_events)
                return
            if kind == "progress":
                fraction, text = value
                self.progress.stop()
                self.progress.configure(mode="determinate", value=fraction)
                if not self.cancel.is_set():
                    self.status_var.set(text)
            elif kind == "finalising":
                self.progress.configure(mode="indeterminate")
                self.progress.start(15)
                self.cancel_button.configure(state="disabled")
                self.status_var.set("Finishing the file. This step cannot be cancelled and may take several minutes…")
            elif kind == "log":
                self._log(value)
            elif kind == "project":
                self._show_project(*value)
            elif kind == "result":
                self._show_result(*value)
            elif kind == "built":
                self._write_report(in_mosaic=value)
                self._show_preview()
            else:
                self._finish_job(failed=kind == "error", message=value)

    def _finish_job(self, failed: bool, message: str) -> None:
        self.busy = False
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)
        self.cancel_button.configure(state="disabled")
        if self.closing:
            self.root.destroy()
            return
        self.status_var.set("Something went wrong. See the log." if failed else message)
        self._refresh()
        if failed:
            self._show_error(message)
        else:
            self._log(message)

    def _request_cancel(self) -> None:
        self.cancel.set()
        self.cancel_button.configure(state="disabled")
        self.status_var.set("Cancelling…")

    def close(self) -> None:
        if not self.busy:
            self.root.destroy()
        elif self.closing or messagebox.askyesno("Still working", "Stop the current work and close? Finished downloads are kept."):
            # A second attempt closes at once, in case a slow connection delays the cancel.
            if self.closing:
                self.root.destroy()
                return
            self.closing = True
            self._request_cancel()

    # ---- the three steps ----------------------------------------------------

    def _last_project(self) -> str:
        try:
            return str(json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))["project_url"])
        except (OSError, ValueError, KeyError, TypeError):
            return ""

    def _connection(self) -> tuple[str, str, int]:
        base_url = self.api_var.get().strip().rstrip("/")
        if not base_url.startswith(("https://", "http://")):
            raise DroneTMError("The API address must start with https:// or http://.")
        try:
            timeout = int(self.timeout_var.get())
        except ValueError:
            timeout = 0
        if timeout < 1:
            raise DroneTMError("The waiting time must be a whole number of seconds, such as 90.")
        return base_url, self.token_var.get().strip(), timeout

    def load_tasks(self) -> None:
        if self.busy:
            return
        project_url = self.project_var.get().strip()
        try:
            slug = parse_project_slug(project_url)
            base_url, token, timeout = self._connection()
        except DroneTMError as exc:
            self._show_error(str(exc))
            return
        project_dir = Path("data") / ("project_" + safe_id(slug))

        def job():
            project = load_project(base_url, slug, TASKS_TEMPLATE, project_dir, token, timeout)
            saved = {}
            for task in project["tasks"]:
                path = orthophoto_path(project_dir / "orthophotos", task["task_id"])
                if is_valid_raster(path):
                    saved[task["task_id"]] = (path.stat().st_size, path.stat().st_mtime)
            if self.cancel.is_set():
                raise Cancelled("Cancelled.")
            self.events.put(("project", (slug, project_dir, project, saved, read_task_report(project_dir / "task_report.csv"))))
            SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
            SETTINGS_PATH.write_text(json.dumps({"project_url": project_url}), encoding="utf-8")
            return "Offline. You can still build a mosaic from saved orthophotos." if project["offline"] else "Tasks loaded."
        self._start_job("Loading tasks from DroneTM…", job)

    def _show_project(self, slug, project_dir, project, saved, outcomes) -> None:
        self.slug, self.project_dir, self.project, self.saved, self.outcomes = slug, project_dir, project, saved, outcomes
        self.again_var.set(False)
        self.ticked = {t["task_id"] for t in project["tasks"] if is_completed(t["status"]) or (project["offline"] and t["task_id"] in saved)}
        self.table.delete(*self.table.get_children())
        for task in project["tasks"]:
            values, tag = self._row(task)
            self.table.insert("", "end", iid=task["task_id"], values=values, tags=(tag,))
        self._show_preview()

    def _show_result(self, task: dict, ok: bool, message: str, saved) -> None:
        if message != "Cancelled":
            result = "FAILED" if not ok else "REUSED" if message.startswith("Reused") else "DOWNLOADED"
            self.outcomes[task["task_id"]] = {"result": result, "message": message}
            self._log(f"{self._task_name(task)}: {message}")
        if ok:
            self.saved[task["task_id"]] = saved
        self._update_row(task)
        self._write_report()

    def _write_report(self, in_mosaic: set[str] | None = None) -> None:
        """One row per task. Building a mosaic never replaces the reason a download failed."""
        rows = []
        for task in self._tasks():
            task_id = task["task_id"]
            outcome = self.outcomes.setdefault(task_id, {})
            if in_mosaic is not None:
                outcome["in_mosaic"] = task_id in in_mosaic
            local = task_id in self.saved
            known = outcome.get("result") == "FAILED" or local
            rows.append({"task_id": task_id, "task_number": task["number"], "status": task["status"],
                         "selected": task_id in self.ticked, "download_ok": local,
                         "result": known and outcome.get("result") or ("REUSED" if local else "NOT_DOWNLOADED"),
                         "message": outcome.get("message", "") if known else "", "in_mosaic": outcome.get("in_mosaic", False),
                         "file_path": str(orthophoto_path(self.project_dir / "orthophotos", task_id)) if local else ""})
        try:
            write_task_report(rows, self.project_dir / "task_report.csv")
        except PermissionError:
            self._log("task_report.csv is open in another program, so it was not updated. Close it before the next step.")

    def download_selected(self) -> None:
        selected = self._to_download()
        if not selected:
            return
        try:
            base_url, token, timeout = self._connection()
        except DroneTMError as exc:
            self._show_error(str(exc))
            return
        if not self.project["uuid"]:
            self._show_error("Connect to the internet and press Load tasks before downloading.")
            return
        photo_dir, uuid, force = self.project_dir / "orthophotos", self.project["uuid"], self.again_var.get()
        by_id = {t["task_id"]: t for t in selected}

        def job():
            started, lock = time.monotonic(), threading.Lock()
            done = succeeded = received = 0

            def report():
                speed = received / 1e6 / max(time.monotonic() - started, 0.1)
                self.events.put(("progress", (done / len(selected), f"Downloading: {done} of {len(selected)} done, {size_text(received)} received ({speed:.1f} MB/s)")))

            def on_bytes(count):
                nonlocal received
                with lock:
                    received += count
                report()

            def on_result(task_id, ok, message):
                nonlocal done, succeeded
                done, succeeded = done + 1, succeeded + ok
                info = orthophoto_path(photo_dir, task_id).stat() if ok else None
                self.events.put(("result", (by_id[task_id], ok, message, info and (info.st_size, info.st_mtime))))
                report()

            report()
            download_many(list(by_id), photo_dir, on_result, base_url=base_url, project_id=uuid, path_template=PHOTO_TEMPLATE,
                          token=token, timeout=timeout, force=force, cancel=self.cancel, on_bytes=on_bytes)
            if self.cancel.is_set():
                return f"Cancelled. {succeeded} finished download{'s' * (succeeded != 1)} kept."
            failed = len(selected) - succeeded
            return f"{succeeded} downloaded." if not failed else f"{succeeded} downloaded, {failed} not available. The reason is shown in the table."
        self._start_job("Downloading orthophotos…", job)

    def build_local_mosaic(self) -> None:
        tasks = self._to_build()
        if not tasks:
            return
        project_dir = self.project_dir
        sources = [orthophoto_path(project_dir / "orthophotos", t["task_id"]) for t in tasks]

        def job():
            summary = build_mosaic(sources, project_dir / "mosaic.tif", cancel=self.cancel,
                                   on_progress=lambda f: self.events.put(("progress", (f, f"Building the mosaic: {f:.0%}"))),
                                   on_finalise=lambda: self.events.put(("finalising", None)))
            output = Path(summary["path"])
            create_preview(output, project_dir / "preview.png")
            self.events.put(("log", f"Saved {output.resolve()}: {summary['width']:,} × {summary['height']:,} pixels, {summary['crs']}, Cloud Optimized GeoTIFF."))
            self.events.put(("built", ({t["task_id"] for t, p in zip(tasks, sources) if p.name not in summary["skipped"]})))
            if output.name != "mosaic.tif":
                return f"mosaic.tif is open in another program, so the new mosaic was saved as {output.name}."
            if summary["skipped"]:
                return f"Mosaic built without {len(summary['skipped'])} damaged file(s). Press Load tasks, then download them again."
            return f"Mosaic built from {summary['source_count']} task{'s' * (summary['source_count'] != 1)}."
        self._start_job("Building the mosaic…", job)

    def open_project_folder(self) -> None:
        open_path(self.project_dir)


def main() -> None:
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled laptop screens
        except (AttributeError, OSError):
            pass
    root = tk.Tk()
    DesktopApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
