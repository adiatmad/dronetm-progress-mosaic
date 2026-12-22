# DroneTM Progress Mosaic

**Turn the finished tasks of a DroneTM project into one image of the whole area, on your own Windows computer.**

The app downloads the orthophoto of each finished task and joins them into one GeoTIFF that you can open in QGIS. Your images stay on your computer. The app never uploads or publishes anything.

> **Status:** the automated tests and the Windows build pass. A full run with a real project on a partner's laptop has not been recorded yet, so check your first mosaic in QGIS before you share it.

## What it does

- Opens a DroneTM project from its page link and lists its tasks by number.
- Downloads several task orthophotos at once, and never downloads a valid saved file again unless you ask.
- Checks every file, including for downloads that were cut off.
- Builds one Cloud Optimized GeoTIFF (COG) with transparent edges. The orthophotos can have different coordinate systems and resolutions.
- Shows a preview and saves a CSV report of every task.
- Works offline with orthophotos that are already saved.

## Install

### What you need

- Windows 10 or 11 (64-bit).
- **64-bit Python 3.11 or 3.12** from [python.org](https://www.python.org/downloads/windows/), with the Python Launcher (`py`). The app does not install Python for you.
- Internet for the first start and for downloads. Later starts work offline.
- Free disk space for the orthophotos, and about 2.5 times their size to build the mosaic.

You do not need administrator rights, QGIS or Git.

### Option 1: ZIP file

1. On this GitHub page, select **Code → Download ZIP**.
2. Extract the ZIP into a folder where it can stay.
3. Double-click `launch_latest.vbs` in the extracted folder.

The first start takes longer because it installs the packages the app needs.

### Option 2: one command, with a Desktop shortcut

If Git is installed, open PowerShell in the folder where you want to keep the app and paste this **single line**:

```powershell
git clone https://github.com/adiatmad/dronetm-progress-mosaic.git; if ($LASTEXITCODE -eq 0) { $repo = Join-Path (Get-Location) 'dronetm-progress-mosaic'; $launcher = Join-Path $repo 'launch_latest.vbs'; $shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path ([Environment]::GetFolderPath('Desktop')) 'DroneTM Progress Mosaic.lnk')); $shortcut.TargetPath = (Join-Path $env:WINDIR 'System32\wscript.exe'); $shortcut.Arguments = "`"$launcher`""; $shortcut.WorkingDirectory = $repo; $shortcut.Save(); Start-Process $shortcut.TargetPath -ArgumentList $shortcut.Arguments -WorkingDirectory $shortcut.WorkingDirectory }
```

It downloads the app, creates a shortcut named **DroneTM Progress Mosaic** on your Desktop, and starts the app.

### Open it next time

Double-click the Desktop shortcut, or `launch_latest.vbs` if you used the ZIP file. With internet, the launcher installs a new version when there is one. Without internet, or if an update fails, it starts the version you already have.

Do not move or rename the folder. If you do, create the shortcut again.

**Installed before 22 December 2026?** The launcher never updates its own files. To get offline start, download the ZIP and copy its `update_and_run.ps1` over the one in your app folder, or run `git pull` there. Your `data` folder is not affected.

## Make your first mosaic

1. Paste the DroneTM project page link (for example, `https://drone.hotosm.org/projects/duut-tasi-50m-metinaro`) and press **Load tasks**. Finished tasks are ticked for you.
2. Press **Download**. If a task fails, the reason appears in its row and the others continue.
3. Press **Build**. Only ticked tasks that are saved on this computer are used.

The highlighted button is always the next step. **Cancel** stops the current step and keeps finished downloads.

**To add tasks later,** open the same project again. Saved files are reused, and failed or new tasks can be downloaded.

**If a task was flown or processed again,** tick it, select **Download again, even if already saved**, and download. DroneTM does not announce new versions, so the app cannot detect this itself. The saved copy is replaced only after the new one is checked.

## Your files

Everything is in `data/project_<PROJECT_ID>/`. **Open folder** in the app takes you there.

| File | What it is |
|---|---|
| `mosaic.tif` | The finished mosaic (COG) |
| `preview.png` | A small picture of the mosaic |
| `task_report.csv` | Each task's number, status, result, reason, file path, and whether it is in the mosaic |
| `orthophotos/` | The downloaded orthophoto of each task |
| `tasks.json` | The last task list, used offline |

Results in the report are `DOWNLOADED`, `REUSED`, `FAILED` or `NOT_DOWNLOADED`. Delete a project's folder only if you want to remove its images and results.

## How the mosaic is made

- Where tasks overlap, the task with the lower number is on top. Whole pixels are used, so colours never mix. There is no blending, so seams can be visible.
- The pixel size is the average of the source orthophotos. The coordinate system is the one most of them use.
- The mosaic is written in blocks, so a large area does not need a large memory.
- Damaged files are left out and reported.
- If `mosaic.tif` is open in QGIS, the new mosaic is saved beside it with the date in its name.

## Prepare a smaller copy for OpenAerialMap

`prepare_oam_cog.bat` makes one smaller copy of an existing `mosaic.tif` for a manual upload to OpenAerialMap (OAM). It needs GDAL, which comes with QGIS.

1. Open **OSGeo4W Shell** from the Start menu.
2. Go to your app folder and run `prepare_oam_cog.bat`. With several projects, it asks which one to use.
3. Check `mosaic_oam.tif` in QGIS.
4. Sign in to the [OAM uploader](https://upload.imagery.hotosm.org/), which opens at the end, and upload the file yourself.

What to know first:

- The copy has 80% of the width and height, about 64% of the pixels, so it shows **less detail**. Keep the original mosaic for analysis.
- It must be under 70 GB when unpacked. This stays below a reported OAM limit of 93 GB.
- An existing `mosaic_oam.tif` is never overwritten, and your original files are not changed.
- Check OAM first for an existing copy of the same area, to avoid duplicates.

## Limits

- A finished task may not have an orthophoto yet. The app reports it and continues with the others.
- Orthophotos with different image types, such as 8-bit and 16-bit, cannot be joined. Build them as separate mosaics.
- API routes and sign-in can differ between DroneTM servers. The app was made for HOT's public server.

## Settings for another DroneTM server

The API address, access token and waiting time are under **Show advanced settings**. The defaults work for HOT's public server.

- The API address must be the API server, not the website. For HOT it is `https://api.drone.hotosm.org`.
- Tasks are read from `/tasks/states/{project_id}`, and orthophotos from `/projects/odm/export/{project_id}/{task_id}/orthophoto/`. If you get error 404 or 401, compare these with the API documentation of your server.
- The token is sent only to the server you set and is never saved.

If the task list cannot be read, [open an issue](https://github.com/adiatmad/dronetm-progress-mosaic/issues) with a sample of the API response. Remove tokens, private links and personal data first.

---

# Technical details

## How updates work

`launch_latest.vbs` reads the latest `main` commit from GitHub and downloads exactly that commit. It installs the version and its packages in a new folder under `.installations\`, checks that the app can load, and only then switches to it. If a step fails, the earlier version stays selected.

`data\`, your orthophotos and local settings are not touched. Older versions stay in `.installations\`.

The tests on GitHub Actions break an update on purpose, before and after the switch, and check that the earlier version and the data survive. Another test checks that the installed version starts offline.

`app.py` and `run_windows.bat` are left from the removed browser version. **Do not delete them:** launchers installed earlier refuse updates without them. `run_windows.bat` now opens the Windows app.

## Rebuild with GDAL (optional)

The app already makes a COG. Use `rebuild_cog.bat` only if you want a GDAL-built `mosaic.vrt` as well. It needs QGIS or OSGeo4W, and at least 60 GiB of free space.

It builds and checks new files first. Only then does it replace `mosaic.vrt` and `mosaic.tif`, and it keeps the old ones as `mosaic.backup-<date>`. Overlaps follow GDAL's own order, so the result can differ from the app's mosaic.

## Single .exe file (experimental)

The **Windows desktop executable** workflow builds `DroneTM-Progress-Mosaic.exe` for every change to `main`. To get it, sign in to GitHub, open a finished run under **Actions**, and download `DroneTM-Progress-Mosaic-Windows-x64`. GitHub keeps it for 30 days. The workflow checks that the file is built correctly, but nobody has confirmed a full run with a real project. A `v*` tag also adds the file to a GitHub Release.

## Tests

```powershell
py -m pip install -r requirements-dev.txt
py -m pytest
```

## License

GNU General Public License v3.0 (GPL-3.0). See [LICENSE](LICENSE).
