# Changelog

All notable changes to FreeShapeoko are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/). While the major version is 0 the add-on is in initial
development: a minor release adds features (and may change behaviour), a patch release only fixes bugs.
1.0.0 is reserved for the first release verified on a real Shapeoko. How to make a release:
[docs/release-process.html](https://joshuaadrian.github.io/freeshapeoko/release-process.html).

## [Unreleased]

### Added

- **Editable textures**: select a Texture toolpath and run **Texture...** again to reopen the wizard with its
  settings and regenerate the cuts in the same operation (name, order and tool controller stay unless you change
  the bit). Cancel leaves the toolpath unchanged. Settings are stored on the toolpath; older textures are filled
  from the toolpath comment when possible, or from defaults and the stored tool, with a note in the Report view.
  Move and Rotate still take the texture with its shapes, and a toolpath template saved after an edit keeps the
  new settings. Docs: Toolpaths reference and README.

- **Grid and rulers over the stock**: a new project (and adding a job to an open document) now draws a grid over
  the stock top, with minor and major lines (1/4 in and 1 in, or 10 mm and 50 mm in metric) counted from the work
  zero, an X ruler along the front edge and a Y ruler along the left edge with ticks and numbers that read the
  distance from the work zero, and an orange work zero marker. They are display-only parts of a "Grid & Rulers"
  group: not in toolpaths, models or G-code, not selectable, and left out of job models, imports and the Select
  tool. A new **Grid & Rulers...** command (Tools toolbar and menu, with an icon) shows or hides them, sets the
  spacing and regenerates them; Repair Shapeoko Jobs and the dialog redraw an existing grid after a stock change.
  Documents without a grid are never changed on their own. Docs: Draw, Edit and Select reference, quick start and
  README.

### Changed

- **Start page shows two actions.** The FreeShapeoko start page (simplified mode, when no project
  is open) used to list 2D Carving, 3D Carving and V-Carve / Sign as separate new-project cards,
  even though each one opened the same New Shapeoko Project dialog where you pick the type. It now
  has **New Shapeoko Project** and **Open File**, and still lists recent files. Docs: Install, quick
  start and README.
- **Layers & Guides** is now also on the Tools toolbar (it was menu-only).
- **3D Relief on a shape now carves only inside that shape.** The wizard has a new **Carve only inside the
  shapes** option (on by default): the stock top stays untouched around the shapes and the dome (or taper, ramp,
  revolve) is cut inside them, with its highest point flush with the stock top. Turn it off to get the previous
  behaviour, where the whole stock around the shapes was cut down to the relief's start level, so a dome on a
  circle meant a 5 mm cut across the whole sheet with the dome left standing. The option is kept with each
  component, so Rebuild in 3D Components gives the same result; existing reliefs are not changed.
- **3D Relief makes its toolpaths by default.** "Create toolpaths now" (3D Rough + 3D Finish) is now ticked, with a
  wait cursor and a log line while they are made. With it unticked the log says the relief has no toolpaths yet,
  because the Simulator, which only plays toolpaths, shows nothing until 3D Rough and 3D Finish exist.
- **The relief is drawn as a smooth shaded surface** instead of FreeCAD's "Flat Lines" mode, which drew every edge
  of its tens of thousands of triangles as a dense dark mesh (long streaks across the whole stock and diagonals
  from its corners) over the stock.
- **3D Rough and 3D Finish on an inside-only relief stay over the shapes.** They used to raster the entire
  stock (a 3.3 in circle on a 12 × 8 in sheet took about three hours of estimated machine time). The passes are
  now limited to the outline offset by the bit radius plus a small margin, and they stop at the lowest point of
  the carved surface instead of the stock bottom, so the same job is about fifteen minutes. Turn off "Carve only
  inside the shapes" and the toolpaths still cover the whole stock. Docs: Toolpaths reference.

### Fixed

- **On Line contours work in FreeCAD 1.1.** The Contour wizard (and a .c2d import or template that
  asked for an on-the-line cut) set the CAM Profile operation's `Side` to `'On'`, but FreeCAD 1.1's
  `Side` enumeration is only Inside and Outside — so a Polyline plus a ball-nose contour failed with
  `'On' is not part of the enumeration in ...Profile.Side`. On Line now turns cutter compensation off
  (`UseComp=False`) on a closed shape, and uses an Engrave operation so an open path is followed at
  the given depth. A failed contour no longer leaves a half-built Profile in the document; that leftover
  was what logged `Profile.ERROR: Check edge selection and Final Depth requirements for profiling open
  edge(s)` when a later toolpath (for example Texture on a rectangle) recomputed the job.
- **No traceback when 3D Rough / Finish bound a relief to the carved region.** The hidden solid used as a
  temporary job stock is now a `Part::FeaturePython` with a view-provider Proxy, so the Job GUI's
  `updateData` can read `Stock.ViewObject.Proxy` (a plain `Part::Feature` has none and raised
  `AttributeError` each time a bound toolpath was made or recomputed).
- **Hovering the stock after a 3D Relief no longer highlights huge triangles.** The CAM solid still
  spans the whole stock (the drop-cutter needs that surface) but it is not selectable in the 3D view.
  When Carve only inside the shapes is on, that solid is hidden and only a display mesh of the carved
  region is shown, so the stock grid and rulers stay visible; pick the relief in the tree (or click
  the carved mesh).
- **Raster roughing on a relief is logged as information, not a warning.** The Report line now reads
  that raster is used because it is faster than Adaptive on a detailed 3D surface, so it no longer
  looks like an error.

- **New Project no longer logs a repair**: creating a job used to go through the restore-hook repair
  path (Path calls `setupStock` before the stock exists, so a brand-new job looked broken). A new
  project printed `FreeShapeoko: repaired job 'Job' (set box stock ...)` and then
  `Created Shapeoko job...`. New jobs now set the stock directly and only log the created-job line.
  Repair still runs for opened files with missing or invalid stock, and for **Repair Shapeoko Jobs**.

## [0.6.0] - 2026-12-03

The rest of the Carbide Create Pro parity list: vector editing extras, editable 3D components, your own
materials and feeds, toolpath templates, and layers with guide lines. Still tested against FreeCAD 1.1.4 only,
not yet on a real Shapeoko.

### Added

- **Vector editing** (#31): Round / Chamfer Corners on any closed shape (all, convex or concave corners; holes
  too; corners too tight for the size are skipped and reported), Weld overlapping shapes into one outline, and
  Edit Nodes on any shape (imported artwork, text, boolean results) as an editable sketch.
- **3D components** (#32): a Revolve profile for 3D Relief (round, cove, cone, ogee, or an open path you draw),
  every wizard run recorded as a component, and the 3D Components dialog to change, reorder or delete
  components and rebuild the relief.
- **Materials & Feeds** (#33): your own materials (based on a built-in, with a feed scale and exact numbers per
  bit) or your own numbers for a built-in, used by New Project and every wizard; per-tool feeds for custom bits
  (per material, or for any material) in Tools & Sharing.
- **Toolpath templates** (#34): Save Toolpath Template stores a job's toolpaths (bits, depths, feeds and
  settings); Apply Toolpath Template makes them again on the shapes you select, group by group.
- **Layers & Guides** (#35): colour-coded design layers you can show, hide or lock, and vertical / horizontal
  guide lines that the Select tool and the Draw tools snap to.

### Known limits

- `.fsbundle` export / import does not yet carry custom materials (custom tools and their feeds do travel).
- Toolpath templates don't save dressups (tabs, dogbones); they are listed as skipped. A template uses its own
  feeds, not the new job's material.


## [0.5.0] - 2026-12-03

The first tagged release. Everything built so far (pull requests #1 to #29, plus this versioning change)
is in it; before this the version in `package.xml` stayed at 0.1.0 while the add-on grew. 0.5.0 matches the
roadmap: its phases 1 to 5 (foundation, wizards, 3D, machine control, Carbide Create Pro parity extras) are
built and tested against FreeCAD 1.1.4 and a fake GRBL controller. **It has not yet been run on a real
Shapeoko.** Pull requests #4 and #5 were stacked on other branches and reached main through #3 and #6.
#26 to #29 landed on main before this release was tagged, so they are part of 0.5.0: repo cleanup, stepped V
walls, chamfer round-over, and wavy / V-bit texture.

### Added

- **Workbench and install** (#1, #2): FreeCAD 1.1 workbench with Draw, Edit and Tools toolbars and a
  FreeShapeoko menu; Addon Manager `package.xml`; LGPL-2.1-or-later licence; loading that works with
  FreeCAD's `exec()` of `Init.py` / `InitGui.py`; Python 3.10 and 3.11 compatibility; CI.
- **Machines and tools** (#1, #2, #3): 14 machine presets (Shapeoko 1, 2, 3, Pro, 4, 5 Pro in their sizes)
  plus custom work areas, machine profiles with bounds checking and per-profile post arguments, and a Carbide 3D
  imperial bit library (21 bits, plus two generic round-over bits added in #28) with feeds and speeds by material and router.
- **GRBL post-processor** (#1): output for Carbide Motion and other GRBL senders (no G43 or canned cycles,
  M6 pause points, safe-Z, spindle dwell, precision and unit options).
- **New Shapeoko Project** (#3): guided 2D carving, 3D carving and V-carve/sign projects, stock sizing,
  Imperial / Metric units, light theme, start page and optional start-up workbench.
- **2D wizards** (#4, #6): SVG/DXF import, Contour (Profile), Pocket, Drilling, V-Carve and Flat-bottom
  V-Carve, Post and Save G-code with preflight checks, Post Settings, toolbar visibility toggle.
- **Phase 2 to 5 roadmap features** (#5, #6): 3D Relief, 3D Rough and 3D Finish wizards, Adaptive clearing,
  Simulate with run-time estimate and collision, gouge and chipload checks, Shapeoko Control (jog, zero,
  BitZero probing, BitSetter tool changes, run G-code), Tiled Post, rotary setup, Workflow Guide, Tools &
  Sharing (`.fsbundle`), Tool Wear, Trace Image, Text on Path, Chamfer, Texture, Carbide Create `.c2d` import,
  adaptive feed by load and adaptive corner feed, Custom G-code blocks, the Check for Updates button.
- **Select tool** (#9, #10): click, drag, box select, Snap to Objects and Snap to Grid, align, distribute and
  Centre in Stock.
- **Rest Machining** (#11), **V-Carve Inlay** (#12), **Two-Sided Setup and Flip Side** (#13) and
  **Dogbone / T-bone corners** (#14).
- **Setup Sheet** (#15): printable HTML / PDF sheet with stock, zero, bit order and a checklist.
- **Nest Parts** (#16, #18): packs parts onto the stock with spacing, margin and rotation steps, by true outline
  (default) or bounding box.
- **Export to Carbide Motion** (#17): one `.nc` with every toolpath, a header, and tool changes Carbide Motion
  prompts for; save anywhere and optionally open in Carbide Motion.
- **Toolpaths follow rotated parts** (#19): Rotate and Nest Parts turn the face copies, custom G-code and tabs.
- **Documentation site** (#22, #23): GitHub Pages site in `docs/` (install, updating, quick start, one
  reference page per area, troubleshooting, contributing) with screenshots from the offscreen GUI harness.
- **Repair Shapeoko Jobs** command, and automatic repair of jobs whose stock is missing or invalid when a
  document is restored (#25).
- **Stepped V walls** (#27): when a V-carve's max depth is deeper than the V-bit's cone, the wall keeps the bit's angle all the way down (end mill terraces, V-bit contours level by level, optional finishing pass). On by default; untick it to cap the depth at the cone.
- **Chamfer / Round-over** (#28): the Chamfer wizard now also takes a round-over bit, sized by the width on top or by the depth, with a live readout. Two generic bits (RO-125 1/8" and RO-250 1/4" radius) are in the library.
- **Texture: wavy grooves and V-bit support** (#29): Texture can cut continuous wavy grooves as well as scoops, with a ball-end or a V-bit.
- **Versioning** (this release): `freeshapeoko_version.py` as the single source of the version; the version in
  the Report line on workbench activation, About, the update dialog (which also shows the latest version on
  main), the docs header and footer and the README badge; this changelog and its docs page; the release
  process; `tests/test_version.py`.

### Changed

- **New Shapeoko Job is now part of New Shapeoko Project**, which can add a job to the open document
  (selected objects become the models). `FreeShapeoko_NewJob` stays registered as an alias that opens the same
  dialog (#24).
- The post-create "How would you like to start?" popups for 2D, 3D and V-carve projects are gone; a new
  project opens ready to use (#25).
- Stock sizes in the Report view are formatted (`304.8 × 203.2 × 19.05 mm (12 × 8 × 0.75 in)`, no long
  decimals) and the full traceback is shown when job creation fails (#24, #25).
- Docs audited against the code: command tables, README, ROADMAP and screenshots brought up to date, including the #26 to #29 features.
- **Repo cleanup** (#26): dropped the committed `MagicMock` test artifact, stopped the profile test writing it, and moved historical developer notes to `docs/dev/`. Contributing now covers test isolation (`FREECAD_USER_HOME`, `FS_ICONS_OUT`) and the rule that every change updates the docs in the same pull request.

### Fixed

- Report view filled with bare `RuntimeError` lines while drawing; creating a shape no longer recomputes
  every toolpath (#8).
- CI hang in the post-processor tests (#7).
- V-Carve toolbar and menu opened a "Coming Soon" message because a stub command shadowed the real one;
  command names are now checked for duplicates (#21).
- `creation of box failed` when creating a job from empty sketches or zero-height objects, and when opening
  a document that holds such a job (#24, #25).
- Strict lint: the code base is flake8-clean and CI fails on any finding (#20).
- Removed a leftover `Pocket Wizard (Coming Soon)` command that was registered but in no menu or toolbar.

[Unreleased]: https://github.com/joshuaadrian/freeshapeoko/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/joshuaadrian/freeshapeoko/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/joshuaadrian/freeshapeoko/releases/tag/v0.5.0
