# DroneTM Progress Mosaic

A local-first tool for turning completed DroneTM task orthophotos into a project-wide progress mosaic. It is designed for Windows users and keeps imagery on your computer unless you explicitly upload or share it.

## What it does

- Connects to a DroneTM API endpoint you configure.
- Finds task records and lets you select which states count as completed.
- Downloads task orthophotos with retries and resumable local caching.
- Validates downloaded rasters before keeping them.
- Merges compatible GeoTIFFs into a georeferenced mosaic, handling different source CRSs by warping to a common CRS.
- Shows a preview and exports a CSV task/download report.
- Keeps the download cache so a rerun does not need to download files that are already valid.

## Install and launch (Windows GUI)

### Requirements

- Windows 10 or 11 (64-bit).
- An internet connection each time you launch the app. The launcher checks GitHub for updates before starting.
- **64-bit Python 3.11 or 3.12**, with the Windows Python Launcher (`py`) available. Install it from [python.org](https://www.python.org/downloads/windows/).
- A writable folder for the repository and enough free disk space for the Python environment and downloaded orthophotos.

You do not need to install Python packages manually. The launcher creates a private virtual environment and installs the application dependencies for you. It does not install Python itself.

### First-time installation (recommended: clone + Desktop shortcut)

If Git is installed, open PowerShell in the folder where you want to keep the application and paste this **single line**:

```powershell
git clone https://github.com/adiatmad/dronetm-progress-mosaic.git; if ($LASTEXITCODE -eq 0) { $repo = Join-Path (Get-Location) 'dronetm-progress-mosaic'; $launcher = Join-Path $repo 'launch_latest.vbs'; $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'DroneTM Progress Mosaic.lnk')); $shortcut.TargetPath = (Join-Path $env:WINDIR 'System32\\wscript.exe'); $shortcut.Arguments = "`"$launcher`""; $shortcut.WorkingDirectory = $repo; $shortcut.Save(); Start-Process $shortcut.TargetPath -ArgumentList $shortcut.Arguments -WorkingDirectory $shortcut.WorkingDirectory }
```

This command clones the repository, creates a Desktop shortcut named **DroneTM Progress Mosaic**, and starts the app. You can clone it into any folder. The shortcut stores the clone's location.

### Open it next time

Double-click **DroneTM Progress Mosaic** on your Desktop. The launcher checks for the latest `main` commit, installs a new version when needed, and opens the native Windows GUI.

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

The updater keeps previous releases under `.installations\\` and uses an atomic launcher-state file to select the active version. It preserves your root `data\\` folder, source orthophotos, and local configuration. If a staged update fails, the previous active version remains selected.

**Important:** The launcher needs internet access on every start because it checks GitHub before opening the GUI. It requires the Windows Python Launcher and Python 3.11 or 3.12; it does not install Python, require administrator privileges, or modify the system PATH.

### Run your first mosaic

1. Paste the DroneTM project page URL (for example, `https://drone.hotosm.org/projects/duut-tasi-50m-metinaro`).
2. Keep the default API base URL: `https://api.drone.hotosm.org`. Change it only if your DroneTM deployment uses another API host.
3. Enter a bearer token only if your deployment requires one.
4. Click **Load tasks** and review the task list.
5. Select the tasks you want, then click **Download selected**.
6. Click **Build mosaic** to create the GeoTIFF mosaic, preview, and task report.

Your downloaded orthophotos and outputs are stored locally under `data/project_<PROJECT_ID>/`. A valid cached orthophoto is reused on later runs.

### Optional: legacy Streamlit interface

The recommended launcher above opens the native Windows GUI. If you specifically need the older browser-based interface, double-click `run_windows.bat`. It creates or reuses a root `.venv\\` environment and starts Streamlit in your browser. This legacy path is separate from the recommended native GUI launcher.

### Alternative: single-file desktop executable (experimental)

The `Windows desktop executable` GitHub Actions workflow builds `DroneTM-Progress-Mosaic.exe` on a Windows runner. To request a build, open **Actions → Windows desktop executable → Run workflow** in GitHub. Download the `DroneTM-Progress-Mosaic-Windows-x64` artifact from that run. A `v*` tag also attaches the executable to a GitHub Release.

This packaging path remains **experimental until a Windows build completes and the executable is smoke-tested**. The workflow runs unit tests, verifies bundled dependency imports, and checks that the executable entry point targets the native Tkinter GUI rather than a localhost browser server. CI does not interact with the GUI or prove it can connect to your DroneTM account or download a real orthophoto. The first real-project run remains an acceptance check.

## One-click local workflows (Windows)

After extracting the repository into your local project folder, you can use these two separate launchers:

- **`launch_latest.vbs`** — double-click to check GitHub's latest `main` commit, stage and activate a new release when the commit changes, then start the native Tkinter Windows GUI. It uses the full Windows PowerShell path, so PowerShell does not need to be on PATH.
- **`rebuild_cog.bat`** — double-click to rebuild `mosaic.vrt` and a physical `mosaic.tif` Cloud Optimized GeoTIFF from existing local `task_*.tif` files. It uses the project's default `data/project_duut-tasi-50m-metinaro/orthophotos` folder; if that folder is missing, it asks you for the source folder.

### Updater safety

The updater resolves the current `main` commit through GitHub's commits API and downloads `zipball/<exact-40-character-SHA>`. It mirrors the archive into a **new staging directory** with `robocopy /MIR`, excluding `data/`, `.git/`, `.venv/`, `.streamlit/`, local configuration and raster outputs. It installs dependencies and runs an import smoke test in staging before creating a timestamped sibling release under `.installations/`. The active release is selected by an atomically replaced `.launcher-state.json` pointer; prior release folders are retained. A dependency failure leaves the old pointer untouched, while a post-switch failure atomically restores the old pointer rather than copying source files back over a live install. Local `data/`, source orthophotos and the root environment are not overwritten. The first launch needs internet access and supported 64-bit Python 3.11 or 3.12.

GitHub Actions includes a Windows fault-injection test that deliberately fails the staged dependency step and a second test that fails immediately after pointer activation. Both must prove that the prior release remains selected and the local data sentinel survives.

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

## Native GUI and large-mosaic memory behavior\n\nThe recommended `launch_latest.vbs` path starts a Tkinter Windows desktop window directly. It does not create a localhost server or consume a browser tab. The existing Streamlit `app.py` remains available as a legacy fallback. Its mosaic output section now shows the local file path and opens the project folder instead of passing the full GeoTIFF into a download widget; this avoids the reported `MemoryError` caused by reading the entire large mosaic into application memory.\n\nFor a separate command-line-style COG rebuild, double-click `rebuild_cog.bat`. It runs the OSGeo4W/GDAL workflow on the existing local orthophotos.\n\n## API settings

Defaults are based on the currently documented DroneTM-style routes, but deployments can differ. Check the API docs for your instance if requests return 404 or 401.

- API base URL: `https://api.drone.hotosm.org` (the web app uses `https://drone.hotosm.org`).
- Task-state path template: `/tasks/states/{project_id}`
- Per-task orthophoto path template: `/projects/odm/export/{project_id}/{task_id}/orthophoto/`

The app lets you change both templates. The base URL must point to the API server, not the frontend; for HOT’s public instance use `https://api.drone.hotosm.org`, without the route suffix. A bearer token is sent only to the DroneTM host you configure. Project UUID resolution uses the project detail endpoint, which accepts the project slug on the current HOT DroneTM API. Do not paste credentials into public issues or screenshots.

The task parser accepts common list/dictionary response shapes. If your deployment returns an unusual schema, download the API response from your browser/API docs and open an issue with a **redacted** sample (remove tokens, private URLs, and personal data).

## Local files and reruns

Files are saved under `data/project_<PROJECT_ID>/`:

- `orthophotos/`: validated per-task GeoTIFFs
- `mosaic.tif`: generated mosaic
- `preview.png`: quicklook image
- `task_report.csv`: status, result (`DOWNLOADED`, `REUSED`, or `FAILED`), download outcome, and file path for each task

**Safe to rerun:** every run refreshes DroneTM's task list. A valid cached GeoTIFF is reused without a network download; failed or invalid files are retried on the next run, and newly processed tasks are picked up automatically. The report is a current-run snapshot, not a historical log. A failed download stays visible as `FAILED`; it is not permanently skipped or treated as a valid image. A retry can only succeed once DroneTM actually serves a valid orthophoto. Delete that project's folder only if you intentionally want to clear its local cache and generated outputs. Large orthophotos can require substantial free disk space and memory; build the mosaic after enough source files have downloaded.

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
