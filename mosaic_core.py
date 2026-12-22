from __future__ import annotations
import csv, json, os, re, shutil, threading, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from math import ceil
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse, unquote
import numpy as np
import rasterio
import requests
from PIL import Image
from rasterio.enums import ColorInterp, MaskFlags, Resampling
from rasterio.shutil import copy as raster_copy
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from rasterio.windows import Window

COMPLETED_DEFAULT = {"IMAGE_PROCESSING_FINISHED", "COMPLETED", "COMPLETE", "FINISHED"}

class DroneTMError(RuntimeError):
    pass

class DroneTMOffline(DroneTMError):
    """DroneTM could not be reached at all, so locally saved data may be used instead."""

class Cancelled(DroneTMError):
    pass

def is_completed(status: str) -> bool:
    status = (status or "").strip().upper()
    return status in COMPLETED_DEFAULT or any(word in status for word in ("FINISH", "COMPLETE", "DONE"))

def orthophoto_path(photo_dir: Path, task_id: Any) -> Path:
    return photo_dir / ("task_" + safe_id(task_id) + ".tif")

def safe_id(value: Any) -> str:
    result = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value).strip()).strip("._-")
    if not result:
        raise ValueError("Project/task ID must contain letters or numbers.")
    return result[:120]

def build_url(base_url: str, template: str, **values: Any) -> str:
    try:
        path = template.format(**{k: str(v) for k, v in values.items()})
    except KeyError as exc:
        raise DroneTMError(f"Unknown URL placeholder: {exc}") from exc
    return urljoin(base_url.rstrip("/") + "/", path.lstrip("/"))


def parse_project_slug(project_url: str) -> str:
    """Extract a DroneTM project slug from a project page URL."""
    parsed = urlparse(project_url.strip())
    if parsed.scheme != "https" or parsed.netloc.lower() != "drone.hotosm.org":
        raise DroneTMError("Enter a DroneTM project URL like https://drone.hotosm.org/projects/project-slug.")
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0] != "projects" or not parts[1]:
        raise DroneTMError("Project URL must use the /projects/<project-slug> format.")
    return parts[1]


def fetch_project(base_url: str, project_slug: str, token: str = "", timeout: int = 90) -> dict[str, Any]:
    """Read the project detail: its UUID, name and numbered tasks."""
    url = build_url(base_url, "/projects/{project_id}", project_id=project_slug)
    try:
        response = make_session(token).get(url, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else "unknown"
        # DroneTM answers 403, not 404, when a project link does not exist.
        hint = " Check the project link. A private project also needs an access token." if code in (401, 403) else " Check the project link and DroneTM base URL." if code == 404 else ""
        raise DroneTMError(f"Could not resolve project link (HTTP {code}).{hint}") from exc
    except ValueError as exc:
        raise DroneTMError("DroneTM project detail did not return valid JSON. Check that the base URL points to the API server, not the web frontend.") from exc
    except requests.RequestException as exc:
        raise DroneTMOffline(f"Could not reach DroneTM. Check your internet connection. ({exc})") from exc

    if not isinstance(payload, dict):
        raise DroneTMError("DroneTM project detail returned an unexpected response.")
    if not (payload.get("id") or payload.get("project_id")):
        raise DroneTMError("DroneTM project detail did not contain a project UUID.")
    return payload


def resolve_project_uuid(base_url: str, project_slug: str, token: str = "", timeout: int = 90) -> str:
    """Resolve a public project slug to the UUID required by orthophoto exports."""
    project = fetch_project(base_url, project_slug, token, timeout)
    return str(project.get("id") or project.get("project_id"))


def make_session(token: str = "") -> requests.Session:
    from requests.adapters import HTTPAdapter
    from urllib3.util.retry import Retry
    session = requests.Session()
    retry = Retry(total=3, backoff_factor=1,
                  status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=frozenset({"GET"}), respect_retry_after_header=True)
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "dronetm-progress-mosaic/0.1"
    if token.strip():
        session.headers["Authorization"] = "Bearer " + token.strip()
    return session

def _pick(obj: dict, keys: tuple[str, ...]):
    return next((obj[k] for k in keys if k in obj and obj[k] is not None), None)

def normalize_tasks(payload: Any) -> list[dict[str, Any]]:
    candidate = payload
    if isinstance(candidate, dict):
        for key in ("tasks", "results", "data", "items", "states"):
            if key in candidate:
                candidate = candidate[key]
                break
    if isinstance(candidate, list):
        iterable = candidate
    elif isinstance(candidate, dict):
        iterable = []
        for key, value in candidate.items():
            if isinstance(value, dict):
                row = dict(value)
                row.setdefault("task_id", key)
            else:
                row = {"task_id": key, "status": value}
            iterable.append(row)
    else:
        raise DroneTMError("Expected a list or JSON object of task states.")
    records, seen = [], set()
    for item in iterable:
        if isinstance(item, (str, int)):
            task_id, status, raw = str(item), "", {"task_id": item}
        elif isinstance(item, dict):
            value = _pick(item, ("task_id", "taskId", "id", "task"))
            if isinstance(value, dict):
                value = _pick(value, ("id", "task_id"))
            if value is None:
                continue
            state = _pick(item, ("state", "status", "task_state", "task_status", "taskStatus", "processing_state", "processing_status"))
            if isinstance(state, dict):
                state = _pick(state, ("state", "status", "name"))
            task_id, status, raw = str(value), str(state or "").strip(), item
        else:
            continue
        if task_id not in seen:
            records.append({"task_id": task_id, "status": status, "raw": raw})
            seen.add(task_id)
    if not records:
        raise DroneTMError("No task IDs recognized. Check the task-state response schema.")
    return records

def fetch_tasks(base_url: str, project_id: str, path_template: str, token: str = "", timeout: int = 90):
    url = build_url(base_url, path_template, project_id=safe_id(project_id))
    try:
        response = make_session(token).get(url, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.HTTPError as exc:
        code = exc.response.status_code if exc.response is not None else "unknown"
        hint = " Check authentication." if code in (401, 403) else " Check the base URL and route." if code == 404 else ""
        raise DroneTMError(f"DroneTM returned HTTP {code}.{hint}") from exc
    except requests.RequestException as exc:
        raise DroneTMOffline(f"Could not reach DroneTM. Check your internet connection. ({exc})") from exc
    except ValueError as exc:
        raise DroneTMError("Task endpoint did not return valid JSON.") from exc
    return normalize_tasks(payload), payload

def load_project(base_url: str, slug: str, tasks_template: str, project_dir: Path,
                 token: str = "", timeout: int = 90) -> dict[str, Any]:
    """Load a project and its numbered tasks, falling back to local data when offline."""
    saved = project_dir / "tasks.json"
    try:
        detail = fetch_project(base_url, slug, token, timeout)
        uuid = str(detail.get("id") or detail.get("project_id"))
        records, _ = fetch_tasks(base_url, uuid, tasks_template, token, timeout)
    except DroneTMOffline:
        if saved.is_file():
            return {**json.loads(saved.read_text(encoding="utf-8")), "offline": True}
        local = sorted((project_dir / "orthophotos").glob("task_*.tif"))
        if not local:
            raise
        return {"uuid": "", "name": slug, "offline": True,
                "tasks": [{"task_id": p.stem.removeprefix("task_"), "status": "", "number": None} for p in local]}
    numbers = {str(t.get("id")): t.get("project_task_index") for t in detail.get("tasks") or [] if isinstance(t, dict)}
    tasks = [{"task_id": r["task_id"], "status": r["status"], "number": numbers.get(r["task_id"])} for r in records]
    tasks.sort(key=lambda t: (t["number"] is None, t["number"] or 0))
    project = {"uuid": uuid, "name": str(detail.get("name") or slug), "tasks": tasks}
    project_dir.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps(project), encoding="utf-8")
    return {**project, "offline": False}

def _is_complete_tiff(src) -> bool:
    """A cut-off download still opens; its header then points at blocks past the end of the file."""
    if src.driver != "GTiff":
        return True
    size = Path(src.name).stat().st_size
    for band in src.indexes if src.interleaving != rasterio.enums.Interleaving.pixel else (1,):
        for (row, col), _ in src.block_windows(band):
            offset = src.get_tag_item(f"BLOCK_OFFSET_{col}_{row}", "TIFF", bidx=band)
            length = src.get_tag_item(f"BLOCK_SIZE_{col}_{row}", "TIFF", bidx=band)
            if offset and int(offset) + int(length or 0) > size:
                return False
    return True

def is_valid_raster(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < 16:
            return False
        with rasterio.open(path) as src:
            return src.width > 0 and src.height > 0 and src.count > 0 and src.crs is not None and _is_complete_tiff(src)
    except Exception:
        return False

def _download_problem(response: requests.Response) -> str:
    code = response.status_code
    try:
        detail = str(response.json().get("detail") or "")
    except (ValueError, AttributeError):
        detail = ""
    if code == 404:
        return "Not on DroneTM yet"
    if code in (401, 403):
        return detail or f"DroneTM refused access (HTTP {code}). Check the access token."
    return f"DroneTM returned HTTP {code}. {detail}".strip()

def download_orthophoto(base_url: str, project_id: str, task_id: str, path_template: str,
                        destination: Path, token: str = "", timeout: int = 180, attempts: int = 3,
                        force: bool = False, cancel: threading.Event | None = None,
                        on_bytes: Callable[[int], None] | None = None):
    """Download one orthophoto. With force, the saved copy is replaced only once the new one is valid."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not force and is_valid_raster(destination):
        return True, "Reused cached GeoTIFF"
    url = build_url(base_url, path_template, project_id=safe_id(project_id), task_id=safe_id(task_id))
    session = make_session(token)
    temporary = destination.with_suffix(destination.suffix + ".part")
    error = "Download failed"
    try:
        for attempt in range(1, attempts + 1):
            if cancel and cancel.is_set():
                return False, "Cancelled"
            # The session already retries busy servers, so only a transfer that breaks midway is repeated here.
            try:
                response = session.get(url, stream=True, timeout=timeout)
            except requests.RequestException as exc:
                return False, f"DroneTM did not respond. Try again later. ({exc})"
            with response:
                try:
                    response.raise_for_status()
                except requests.HTTPError as exc:
                    return False, _download_problem(exc.response if exc.response is not None else response)
                if "application/json" in response.headers.get("content-type", "").lower():
                    return False, "DroneTM returned a message instead of an image. The orthophoto may not be ready."
                try:
                    with temporary.open("wb") as output:
                        for chunk in response.iter_content(1024 * 1024):
                            if cancel and cancel.is_set():
                                return False, "Cancelled"
                            output.write(chunk)
                            if on_bytes:
                                on_bytes(len(chunk))
                except requests.RequestException as exc:
                    error = f"The connection dropped during the download: {exc}"
                else:
                    if is_valid_raster(temporary):
                        os.replace(temporary, destination)
                        return True, f"Downloaded ({destination.stat().st_size / 1048576:.1f} MiB)"
                    error = "The downloaded file is incomplete or is not a georeferenced image."
            if attempt < attempts:
                time.sleep(attempt)
        return False, error
    except OSError as exc:
        return False, f"Could not save the file: {exc}"
    finally:
        temporary.unlink(missing_ok=True)

def download_many(task_ids: list[str], photo_dir: Path, on_result: Callable[[str, bool, str], None],
                  workers: int = 3, **options: Any) -> None:
    """Download several orthophotos at once; options are passed to download_orthophoto."""
    with ThreadPoolExecutor(workers) as pool:
        jobs = {pool.submit(download_orthophoto, task_id=t, destination=orthophoto_path(photo_dir, t), **options): t
                for t in task_ids}
        for job in as_completed(jobs):
            on_result(jobs[job], *job.result())

def _has_alpha(src) -> bool:
    return ColorInterp.alpha in src.colorinterp

def _read_onto_grid(src, window: Window, grid, colours: int):
    """Read src where it covers this block of the grid: (rows, cols, colours, visible) or None."""
    left, top, res_x, res_y = grid
    x0, y0 = left + window.col_off * res_x, top - window.row_off * res_y
    bounds = src.bounds
    # Keep the block pixels whose centre lies inside the source.
    c0, c1 = max(0, ceil((bounds.left - x0) / res_x - 0.5)), min(window.width, ceil((bounds.right - x0) / res_x - 0.5))
    r0, r1 = max(0, ceil((y0 - bounds.top) / res_y - 0.5)), min(window.height, ceil((y0 - bounds.bottom) / res_y - 0.5))
    if c0 >= c1 or r0 >= r1:
        return None
    # Nearest source pixel for each block pixel; 1e-6 absorbs floating-point noise on aligned grids.
    sx, sy = src.res
    columns = np.clip(np.floor((x0 + (np.arange(c0, c1) + 0.5) * res_x - bounds.left) / sx + 1e-6).astype(int), 0, src.width - 1)
    lines = np.clip(np.floor((bounds.top - y0 + (np.arange(r0, r1) + 0.5) * res_y) / sy + 1e-6).astype(int), 0, src.height - 1)
    part = Window(columns[0], lines[0], columns[-1] - columns[0] + 1, lines[-1] - lines[0] + 1)
    image = src.read(list(range(1, colours + 1)), window=part)
    visible = src.dataset_mask(window=part) > 0
    if not (np.diff(columns) == 1).all() or not (np.diff(lines) == 1).all():
        pick = np.ix_(lines - lines[0], columns - columns[0])
        image, visible = image[(slice(None), *pick)], visible[pick]
    if all(MaskFlags.all_valid in flags for flags in src.mask_flag_enums):
        visible &= image.any(axis=0)  # no transparency information: black borders are empty
    return slice(r0, r1), slice(c0, c1), image, visible

def _write_mosaic(sources, path: Path, crs, colours: int, on_progress, cancel) -> None:
    """Paste the sources, first one on top, into a tiled GeoTIFF with an alpha band."""
    res_x, res_y = (sum(axis) / len(sources) for axis in zip(*(src.res for src in sources)))
    edges = list(zip(*(src.bounds for src in sources)))
    left, bottom, right, top = min(edges[0]), min(edges[1]), max(edges[2]), max(edges[3])
    width, height = max(1, round((right - left) / res_x)), max(1, round((top - bottom) / res_y))
    dtype = sources[0].dtypes[0]
    opaque = np.iinfo(dtype).max if np.issubdtype(dtype, np.integer) else 255
    step = 2048
    blocks = [Window(x, y, min(step, width - x), min(step, height - y))
              for y in range(0, height, step) for x in range(0, width, step)]
    with rasterio.open(path, "w", driver="GTiff", width=width, height=height, count=colours + 1, dtype=dtype, crs=crs,
                       transform=from_origin(left, top, res_x, res_y), tiled=True, blockxsize=512, blockysize=512,
                       compress="deflate", zlevel=1, num_threads="ALL_CPUS", bigtiff="IF_SAFER", sparse_ok=True,
                       photometric="RGB" if colours == 3 else "MINISBLACK", alpha="YES") as output:
        for index, window in enumerate(blocks, 1):
            if cancel and cancel.is_set():
                raise Cancelled("Cancelled. The previous mosaic was not changed.")
            block = np.zeros((colours + 1, window.height, window.width), dtype=dtype)
            for src in sources:
                part = _read_onto_grid(src, window, (left, top, res_x, res_y), colours)
                if part is None:
                    continue
                rows, cols, image, visible = part
                target = block[:, rows, cols]
                # Decide per pixel, not per band, so overlapping tasks never mix colours.
                paint = visible & (target[-1] == 0)
                np.copyto(target[:-1], image, where=paint)
                target[-1][paint] = opaque
                if block[-1].all():
                    break
            if block[-1].any():
                output.write(block, window=window)
            if on_progress:
                on_progress(index / len(blocks))

def build_mosaic(source_paths: list[Path], output_path: Path, on_progress: Callable[[float], None] | None = None,
                 on_finalise: Callable[[], None] | None = None, cancel: threading.Event | None = None) -> dict[str, Any]:
    """Merge orthophotos into one Cloud Optimized GeoTIFF. Damaged files are skipped and reported."""
    paths = [Path(p) for p in source_paths if is_valid_raster(Path(p))]
    skipped = [Path(p).name for p in source_paths if Path(p) not in paths]
    if not paths:
        raise DroneTMError("No valid GeoTIFFs available. Download at least one orthophoto.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    needed = int(2.5 * sum(p.stat().st_size for p in paths))
    free = shutil.disk_usage(output_path.parent).free
    if free < needed:
        raise DroneTMError(f"Not enough disk space. The mosaic needs about {needed / 1e9:.1f} GB free; this drive has {free / 1e9:.1f} GB.")
    temporary = output_path.with_name(output_path.stem + ".part.tif")
    candidate = output_path.with_name(output_path.stem + ".cog.part.tif")
    opened = []
    try:
        with rasterio.Env(GDAL_NUM_THREADS="ALL_CPUS", GDAL_CACHEMAX=512 * 1024 * 1024):
            for path in paths:
                opened.append(rasterio.open(path))
            datasets = list(opened)
            crs = Counter(ds.crs for ds in datasets).most_common(1)[0][0]
            bands = {ds.count - _has_alpha(ds) for ds in datasets}
            if len({ds.dtypes[0] for ds in datasets}) > 1 or (len(bands) > 1 and min(bands) < 3):
                raise DroneTMError("These orthophotos have different image types and cannot be combined. Build them as separate mosaics.")
            sources = []
            for ds in datasets:
                if ds.crs != crs:
                    ds = WarpedVRT(ds, crs=crs, resampling=Resampling.bilinear, add_alpha=not _has_alpha(ds) and ds.nodata is None)
                    opened.append(ds)
                sources.append(ds)
            _write_mosaic(sources, temporary, crs, min(bands), on_progress, cancel)
            if on_finalise:
                on_finalise()
            raster_copy(temporary, candidate, driver="COG", compress="DEFLATE", predictor="YES", bigtiff="IF_SAFER",
                        num_threads="ALL_CPUS", overview_resampling="AVERAGE")
        try:
            os.replace(candidate, output_path)
        except PermissionError:  # Windows: the old mosaic is open, usually in QGIS. Keep the finished work.
            output_path = output_path.with_name(f"{output_path.stem}_{time.strftime('%Y%m%d-%H%M%S')}.tif")
            os.replace(candidate, output_path)
        with rasterio.open(output_path) as result:
            return {"path": str(output_path), "width": result.width, "height": result.height,
                    "bands": result.count, "crs": str(result.crs), "bounds": tuple(result.bounds),
                    "size_bytes": output_path.stat().st_size, "source_count": len(paths), "skipped": skipped}
    except DroneTMError:
        raise
    except Exception as exc:
        raise DroneTMError(f"Could not build mosaic: {exc}") from exc
    finally:
        for ds in reversed(opened):
            ds.close()
        temporary.unlink(missing_ok=True)
        candidate.unlink(missing_ok=True)

def create_preview(mosaic_path: Path, preview_path: Path, max_dimension: int = 1400) -> Path:
    with rasterio.open(mosaic_path) as src:
        scale = min(1.0, max_dimension / max(src.width, src.height))
        width, height = max(1, int(src.width * scale)), max(1, int(src.height * scale))
        data = src.read(out_shape=(src.count, height, width), resampling=Resampling.average, masked=True)
        colours = data[:min(3, src.count - _has_alpha(src))]  # an alpha band is not a colour
        visible = ~np.ma.getmaskarray(colours).all(axis=0)
        colours = colours.filled(0).astype(np.float32)
    # One stretch for all bands keeps the real hue; empty areas are transparent, not black.
    low, high = np.nanpercentile(colours[:, visible], [2, 98]) if visible.any() else (0, 1)
    scaled = (np.nan_to_num(np.clip((colours - low) / max(high - low, 1e-6), 0, 1)) * 255).astype(np.uint8)
    rgb = scaled[[0, 1, 2]] if len(scaled) == 3 else scaled[[0, -1, -1]]
    preview_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.dstack((*rgb, visible.astype(np.uint8) * 255))).save(preview_path, format="PNG")
    return preview_path

def read_task_report(path: Path) -> dict[str, dict[str, str]]:
    """Return the last recorded download result of each task."""
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return {row["task_id"]: row for row in csv.DictReader(handle) if row.get("task_id")}

def write_task_report(rows: list[dict[str, Any]], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    columns = ["task_id", "status", "selected", "result", "download_ok", "message", "file_path", "task_number", "in_mosaic"]
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path
