# DroneTM Progress Mosaic

A local-first tool for turning completed DroneTM task orthophotos into a project-wide progress mosaic. It is designed for Windows users and keeps imagery on your computer unless you explicitly upload or share it.

## What it does

- Opens a DroneTM project from its page link and lists its tasks by number.
- Downloads several task orthophotos at once, and never downloads a valid saved file again unless you ask.
- Checks every file, including for downloads that were cut off.
- Builds one Cloud Optimized GeoTIFF (COG) with transparent edges from orthophotos in any mix of coordinate systems, resolutions, and with or without transparency.
- Shows a preview and saves a CSV report of every task.
- Works offline with orthophotos that are already saved.

## Install and launch (Windows GUI)

### Requirements

- Windows 10 or 11 (64-bit).
- An internet connection for the first start and for downloads. Later starts work offline.
- **64-bit Python 3.11 or 3.12**, with the Windows Python Launcher (`py`) available. Install it from [python.org](https://www.python.org/downloads/windows/).
- A writable folder for the repository and enough free disk space for the Python environment and downloaded orthophotos.

You do not need to install Python packages manually. The launcher creates a private virtual environment and installs the application dependencies for you. It does not install Python itself.

### First-time installation (recommended: clone + Desktop shortcut)

If Git is installed, open PowerShell in the folder where you want to keep the application and paste this **single line**:

```powershell
git clone https://github.com/adiatmad/dronetm-progress-mosaic.git; if ($LASTEXITCODE -eq 0) { $repo = Join-Path (Get-Location) 'dronetm-progress-mosaic'; $launcher = Join-Path $repo 'launch_latest.vbs'; $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'DroneTM Progress Mosaic.lnk')); $shortcut.TargetPath = (Join-Path $env:WINDIR 'System32\wscript.exe'); $shortcut.Arguments = "`"$launcher`""; $shortcut.WorkingDirectory = $repo; $shortcut.Save(); Start-Process $shortcut.TargetPath -ArgumentList $shortcut.Arguments -WorkingDirectory $shortcut.WorkingDirectory }
```

This command clones the repository, creates a Desktop shortcut named **DroneTM Progress Mosaic**, and starts the app. You can clone it into any folder. The shortcut stores the clone's location.

### Open it next time

Double-click **DroneTM Progress Mosaic** on your Desktop. The launcher checks for the latest `main` commit, installs a new version when needed, and opens the native Windows GUI.

Without internet, or if an update fails, the launcher starts the version already on the computer.

**Installed before December 2026?** The launcher files themselves are never updated automatically. To get offline start, download the repository again (or run `git pull` in the cloned folder) once. Your `data` folder is not affected.

Keep the cloned repository folder in its original location. If you move or rename it, recreate the Desktop shortcut.

### Alternative: install from ZIP

If you do not use Git:

1. Open this repository on GitHub.
2. Select **Code → Download ZIP**.
3. Extract the ZIP into a permanent folder.
4. Double-click `launch_latest.vbs` inside the extracted folder.

The same launcher setup and automatic update process applies. You do not need Git to run the app or receive updates.

### What the first launch does

The launcher opens a visible PowerShell window and:

1. Checks the latest commit on GitHub.
2. Downloads the source archive for that exact commit.
3. Creates a new staging folder and a private Python environment.
4. Installs the required packages and checks that the application modules can load.
5. Activates the new version only after setup succeeds.
6. Starts the native Tkinter desktop GUI.

The GUI runs directly on Windows. It does not start a localhost server or open a browser tab.

The updater keeps previous releases under `.installations\` and uses an atomic launcher-state file to select the active version. It preserves your root `data\` folder, source orthophotos, and local configuration. If a staged update fails, the previous active version remains selected.

**Important:** The launcher requires the Windows Python Launcher and Python 3.11 or 3.12; it does not require administrator privileges, or modify the system PATH.

### Run your first mosaic

1. Paste the DroneTM project page link (for example, `https://drone.hotosm.org/projects/duut-tasi-50m-metinaro`) and press **Load tasks**. Finished tasks are ticked for you.
2. Press **Download**. If a task fails, the reason appears in its row; the others continue.
3. Press **Build**. Only ticked tasks that are saved on this computer are used.

The highlighted button is always the next step. **Cancel** stops the current step and keeps finished downloads. The API address, access token and waiting time are under **Show advanced settings**; the token is never saved.

If a task was flown or processed again, tick it, select **Download again, even if already saved**, and download. DroneTM does not announce new versions, so the app cannot detect this itself. The saved copy is replaced only after the new one is checked.

Everything is stored under `data/project_<PROJECT_ID>/`.

### The former browser version

The Streamlit browser version was removed. `run_windows.bat` now opens the Windows app. `app.py` and `run_windows.bat` must stay in the repository: launchers installed earlier refuse updates without them.

### Alternative: single-file desktop executable (experimental)

The `Windows desktop executable` GitHub Actions workflow builds `DroneTM-Progress-Mosaic.exe` on a Windows runner. To request a build, open **Actions → Windows desktop executable → Run workflow** in GitHub. Download the `DroneTM-Progress-Mosaic-Windows-x64` artifact from that run. A `v*` tag also attaches the executable to a GitHub Release.

This packaging path remains **experimental until a Windows build completes and the executable is smoke-tested**. The workflow runs unit tests, verifies bundled dependency imports, and checks that the executable entry point targets the native Tkinter GUI rather than a localhost browser server. CI does not interact with the GUI or prove it can connect to your DroneTM account or download a real orthophoto. The first real-project run remains an acceptance check.

## One-click local workflows (Windows)

After extracting the repository into your local project folder, you can use these two separate launchers:

- **`launch_latest.vbs`** — double-click to check GitHub's latest `main` commit, stage and activate a new release when the commit changes, then start the native Tkinter Windows GUI. It uses the full Windows PowerShell path, so PowerShell does not need to be on PATH.
- **`rebuild_cog.bat`** — double-click to rebuild `mosaic.vrt` and a physical `mosaic.tif` Cloud Optimized GeoTIFF from existing local `task_*.tif` files. The Windows app already writes a COG, so you only need this for a GDAL-built VRT. With several projects on the computer, it asks which one to use.

### Updater safety

The updater resolves the current `main` commit through GitHub's commits API and downloads `zipball/<exact-40-character-SHA>`. It mirrors the archive into a **new staging directory** with `robocopy /MIR`, excluding `data/`, `.git/`, `.venv/`, `.streamlit/`, local configuration and raster outputs. It installs dependencies and runs an import smoke test in staging before creating a timestamped sibling release under `.installations/`. The active release is selected by an atomically replaced `.launcher-state.json` pointer; prior release folders are retained. A dependency failure leaves the old pointer untouched, while a post-switch failure atomically restores the old pointer rather than copying source files back over a live install. Local `data/`, source orthophotos and the root environment are not overwritten. If GitHub cannot be reached or the update fails before activation, the active release is started. The first launch needs internet access and supported 64-bit Python 3.11 or 3.12.

GitHub Actions includes a Windows fault-injection test that deliberately fails the staged dependency step and a second test that fails immediately after pointer activation. Both must prove that the prior release remains selected and the local data sentinel survives. A third checks that the installed release starts offline.

### COG rebuild behavior

The COG launcher:
1. Checks for local `task_*.tif` inputs and at least 60 GiB free on the output drive. This is a minimum safety gate, not a guarantee that every mosaic will fit.
2. Builds a timestamped temporary VRT with `gdalbuildvrt`, then a temporary COG using `gdal_translate -of COG -co COMPRESS=DEFLATE -co OVERVIEWS=AUTO`.
3. Validates the candidate using `validate_cloud_optimized_geotiff.py` when available, otherwise `rio cogeo validate`, with GDAL's COG validator as a final supported fallback.
4. Only after validation, archives existing `mosaic.vrt` and `mosaic.tif` and moves the candidates into place. If either replacement fails, it removes any new output and restores the archived outputs.
5. Writes a build log in the project output folder. No upload to OpenAerialMap is attempted.

The script does not download task imagery, alter source orthophotos, or upload to OpenAerialMap. The current overlap behavior is standard GDAL VRT source priority, **not alpha-aware blending**. Review the mosaic preview, coverage, gaps, and seams before publication. If you need alpha-aware blending, treat that as a separate implementation requiring a verified blending method and test imagery.

### Acceptance checks before relying on these launchers

- Run `python -m pytest -q` for the existing application tests and launcher-contract tests.
- On Windows, test the VBS updater once with internet access and a supported Python installation; verify that `data/` and `.venv/` remain in place.
- Test the COG launcher with a small disposable folder of test rasters before using the full project. Verify COG validation, output metadata, and backup/rollback behavior.
- Re-run each launcher to confirm the no-update path works. No OAM upload should occur.

## Mosaic behavior

- Where tasks overlap, the task with the lower number is on top. Whole pixels are used, so colours never mix. There is no blending, so seams can be visible.
- The pixel size is the average of the source orthophotos. The coordinate system is the one most of them use.
- The mosaic is written in blocks, so its size does not depend on memory. Building needs free disk space of about 2.5 times the source files; the app checks this first.
- Damaged files are left out and reported.
- If `mosaic.tif` is open in QGIS, the new mosaic is saved beside it with the date in its name.

## API settings

Defaults are based on the currently documented DroneTM-style routes, but deployments can differ. Check the API docs for your instance if requests return 404 or 401.

- API base URL: `https://api.drone.hotosm.org` (the web app uses `https://drone.hotosm.org`).
- Task-state path template: `/tasks/states/{project_id}`
- Per-task orthophoto path template: `/projects/odm/export/{project_id}/{task_id}/orthophoto/`

The base URL must point to the API server, not the frontend; for HOT’s public instance use `https://api.drone.hotosm.org`, without the route suffix. A bearer token is sent only to the DroneTM host you configure. Project UUID resolution uses the project detail endpoint, which accepts the project slug on the current HOT DroneTM API. Do not paste credentials into public issues or screenshots.

The task parser accepts common list/dictionary response shapes. If your deployment returns an unusual schema, download the API response from your browser/API docs and open an issue with a **redacted** sample (remove tokens, private URLs, and personal data).

## Local files and reruns

Files are saved under `data/project_<PROJECT_ID>/`:

- `orthophotos/`: validated per-task GeoTIFFs
- `mosaic.tif`: generated mosaic (COG)
- `tasks.json`: the last task list, used offline
- `preview.png`: quicklook image
- `task_report.csv`: task number, status, result (`DOWNLOADED`, `REUSED`, `FAILED` or `NOT_DOWNLOADED`), reason, file path, and whether it is in the mosaic

**Safe to rerun:** every run refreshes DroneTM's task list. A valid cached GeoTIFF is reused without a network download; failed or invalid files are retried on the next run, and newly processed tasks are picked up automatically. A failed download stays visible as `FAILED`; it is not permanently skipped or treated as a valid image. A retry can only succeed once DroneTM actually serves a valid orthophoto. Delete that project's folder only if you intentionally want to clear its local cache and generated outputs. Large orthophotos can require substantial free disk space and memory; build the mosaic after enough source files have downloaded.

## Limitations (important)

- A task marked complete may not have an orthophoto available yet. The app reports failures and continues with other tasks.
- The mosaic can be large. Ensure the output disk has enough free space.
- This tool **does not automatically publish to OpenAerialMap**. Publishing and replacing an existing OAM item need separate, verified handling to avoid duplicate or misleading datasets.
- API routes and authentication can vary by DroneTM deployment. Successful task discovery and at least one valid orthophoto download are the acceptance checks for your instance.

## Development and checks

```powershell
py -m pip install -r requirements-dev.txt
py -m pytest
```

## License

GNU General Public License v3.0 (GPL-3.0). See [LICENSE](LICENSE).


## Prepare one reduced-resolution COG for manual OAM upload

Use `prepare_oam_cog.bat` (or run it from OSGeo4W Shell) to prepare a **single** upload candidate from the existing `mosaic.tif`. It does not rebuild the mosaic from source orthophotos.

- Reads the existing project mosaic; if the default path is absent, asks for the source raster.
- Writes a separate `mosaic_oam.tif` at 80% width and height (about 64% of the source pixels), using average resampling. This reduces spatial detail; inspect it before publishing.
- Estimates decoded size from raster dimensions, band sample types, and band count. It enforces a 70 GB decimal safety threshold, below the reported 93 GB OAM limit.
- Validates COG structure, band count, georeferencing, and decoded size before finalizing the new output.
- Never overwrites an existing `mosaic_oam.tif` or candidate file. The original `mosaic.tif`, `mosaic.vrt`, and all `task_*.tif` inputs are read-only to this workflow.
- Opens [the official OAM uploader](https://upload.imagery.hotosm.org/) only after successful local checks. You must sign in and upload manually; the script does not upload, submit credentials, or publish.

Run it from OSGeo4W Shell so `gdalinfo`, `gdal_translate`, and `gdal driver cog validate` are available. The output is a single reduced-resolution raster, not a set of tiles. Keep the original full-resolution mosaic for analysis and archive use.
