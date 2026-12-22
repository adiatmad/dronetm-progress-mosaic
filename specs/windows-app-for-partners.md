# Spec: Windows app for partners and trainees

## Goal
Someone with little GIS experience can open a DroneTM project, download its orthophotos and build a correct mosaic without help, also with weak or no internet.

## Decisions
- One interface: the Tkinter Windows app, in English. The Streamlit version is removed.
- `app.py` and `run_windows.bat` stay as placeholders because installed launchers never update themselves and require them.
- The app builds a COG with the GDAL bundled in rasterio; QGIS/OSGeo4W is not needed.
- Approaches considered for the mosaic: `rasterio.merge` (mixes bands in overlaps, no progress or cancel), a VRT warp (correct, but reading was about ten times slower in a test), and pasting blocks with exact pixel indices (chosen).

## Not included
Task map, blending, automatic OpenAerialMap upload, detection of reprocessed tasks (DroneTM sends no version information), removal of old releases in `.installations`.

## Acceptance
- [x] Automated: overlaps, mixed band counts, projections, resolutions, damaged files, cancel, offline list, and the Load/Download/Build flow in a real window.
- [ ] Manual: one real project on a partner's Windows laptop.
