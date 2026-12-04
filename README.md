# FreeShapeoko

A FreeCAD workbench for enhanced Carbide 3D Shapeoko CNC integration, bringing a workflow closer to Carbide Create Pro directly into FreeCAD.

![FreeShapeoko Version](https://img.shields.io/badge/version-0.6.0-blue)
![FreeCAD Compatibility](https://img.shields.io/badge/FreeCAD-1.1-orange)
![License](https://img.shields.io/badge/license-LGPL--2.1--or--later-green)
[![Docs](https://img.shields.io/badge/docs-GitHub%20Pages-blue)](https://joshuaadrian.github.io/freeshapeoko/)

**Documentation:** https://joshuaadrian.github.io/freeshapeoko/ (install, quick start, and a reference for every tool; the source is in [`docs/`](docs/index.html)).

- **Repository:** https://github.com/joshuaadrian/freeshapeoko
- **Issues (bug reports):** https://github.com/joshuaadrian/freeshapeoko/issues


## 🎯 Overview

FreeShapeoko extends FreeCAD's powerful CAM capabilities with Shapeoko-specific features:

- **Optimized GRBL Post-Processor**: Generates G-code that Carbide Motion and GRBL senders understand
- **Complete Machine Support**: All Shapeoko models (1, 2, 3, Pro, 4, 5 Pro) with 14 presets + custom work areas
- **Comprehensive Tool Library**: 21 Carbide 3D imperial bits plus two generic round-over bits (RO-125, RO-250), with geometry and recommended feeds and speeds (a few entries are flagged unverified below)
- **Machine Profile System**: Save multiple machine configs with persistent storage and bounds checking
- **Streamlined Workflow**: Task-based UI from design to G-code with plain-language operations
- **Pro-style Tools**: Draw and Edit toolbars, Pocket / Contour / V-Carve (with inlays) / Chamfer / Texture / Adaptive / Drilling wizards, 3D Relief, Rough and Finish, Simulate with collision checks, Nest Parts, Export to Carbide Motion and Shapeoko Control (tested against a fake controller only, not yet on a real machine)

## ✨ Features

### Current features

Version <!--ver-->0.6.0<!--/ver--> (see the [changelog](CHANGELOG.md) and [releases](https://github.com/joshuaadrian/freeshapeoko/releases)). The add-on follows [Semantic Versioning](https://semver.org/); while the version starts with 0 it is in initial development and has not yet been verified on a real Shapeoko.

#### ✅ FreeCAD Workbench
- Fully compatible with FreeCAD Addon Manager
- Dedicated toolbar and menu
- Wizards can open as pop-up dialogs (default) or docked in FreeCAD's Tasks panel (FreeShapeoko ▸ Wizards in Tasks Panel)
- Import Carbide Create projects (.c2d): stock, vectors and contour / pocket / V-carve toolpaths, with contour tabs as a Tag dressup (FreeShapeoko ▸ Import Carbide Create, or File ▸ Open)
- **Workflow Guide** (first toolbar button): a docked step list like Carbide Create's Design / Toolpaths flow - Job setup, Design, Toolpaths, Simulate, Save G-code, Run on the machine - that ticks steps off from what is in the document, outlines the next one, shows progress, has buttons for each step's tools and a "?" with help for each step
- **Adaptive feed by load** (Post Settings): feeds follow how much of the bit is in material - slower in full slots, faster in light passes and air - using Simulate's stock model; Simulate's run time uses the same feeds
- **Tool Wear** (menu): cutting time and distance per bit, added when a job finishes in Shapeoko Control (or record a G-code file you ran elsewhere); set a life per bit to get warnings in Save G-code, reset after a bit change
- **Tools & Sharing** (menu): add your own bits (they appear next to the Carbide 3D library in every wizard), each with optional feeds and speeds per material, and export / import machine profiles, custom tools and post settings as one `.fsbundle` file to move them to another computer or share them
- **Materials & Feeds** (menu): add your own materials (based on a built-in, with a feed scale and exact numbers per bit), or change a built-in material's feeds and speeds. They are saved in your FreeCAD user settings, listed in New Shapeoko Project and used by every wizard.
- **Save / Apply Toolpath Template** (menu): save a finished job's toolpaths (bits, depths, feeds and settings, with the group of shapes each one cut) as a named template, then apply it to a new design by mapping each group to the shapes you select.
- **Grid & Rulers** (toolbar / menu): every new project draws a grid over the stock (1/4 in minor and 1 in major lines, or 10 / 50 mm in metric, counted from the work zero) and X / Y rulers along the front and left edges with ticks, numbers that read the distance from the work zero, and an origin marker. Display only (never in toolpaths, models or G-code, not selectable); show / hide them, set the spacing and regenerate from the **Grid & Rulers...** dialog. Old files get a grid only when you press Regenerate.
- **Layers & Guides** (toolbar / menu): colour-coded design layers you can show, hide or lock (locked shapes can't be selected or moved), and horizontal / vertical guide lines that the Select tool and the Draw tools snap to.
- **Rotary setup** (toolbar / menu, Carbide Create Pro / VCarve style wrapped jobs): enter the round stock's diameter and length, which axis the rotary lies along, whether the angle goes out as an A axis (grblHAL, gSender rotary mode, 4-axis GRBL) or on the Y / X letter (rotary on a Shapeoko's Y motor port) and where Z zero is (rotation centre recommended). The stock becomes the unrolled cylinder; design and cut as usual, and Post wraps the Y (or X) moves into degrees (rotary files are always written in mm / G21, even for inch jobs, so the angle and feed are never unit-converted). Simulate shows the cut wrapped round the cylinder (tick off "Wrapped" for the flat layout). Not tested on a real rotary - check the direction, degrees-per-unit setting and Z zero with an air cut first
- **Adaptive corner feed** (Post Settings, off by default, like Carbide Create Pro): slows the feed to a set % for a set distance before and after corners sharper than an angle, and around arcs tighter than a radius. The posted file, Simulate's run time and the chipload check (warns if corners would rub) follow it
- Post Settings has a Custom G-code section: startup sequence, footer and per-tool blocks (before / after each tool change) with {job}, {date}, {tool}, {rpm}... placeholders and safety warnings. Blocks can be conditional: lines `#if first_tool`, `#elif tool_type == "vbit"`, `#else`, `#endif` (in the tool table separate lines with `|`) choose what is posted, using tool_index / first_tool / last_tool / prev_tool / tool_type / tool_dia / rpm / metric / bitsetter / material and `contains()` / `lower()`
- Tiled Post splits a too-big job into tiles along Y, along X or as an X×Y grid, one G-code file per tile
- Clean integration with existing Path workbench

#### ✅ GRBL Post-Processor
- **GRBL-compliant output**: No unsupported G-codes (G43, canned cycles)
- **Carbide Motion compatible**: Proper M6 tool change handling with pause points
- **Metric/Imperial support**: Configurable units
- **Safe operation**: Automatic safe-Z moves at start/end
- **Spindle control**: On/off with configurable startup dwell
- **Clean formatting**: Configurable precision, optional comments and line numbers

#### ✅ Comprehensive Machine Support
**All Shapeoko models with verified specifications:**

**Shapeoko 5 Pro:**
- 2×2 (25" × 25" / 635mm × 635mm × 130mm)
- 4×2 (50" × 25" / 1270mm × 635mm × 130mm)
- 4×4 (50" × 50" / 1270mm × 1270mm × 130mm)

**Shapeoko 4:**
- Standard (17" × 17" / 432mm × 432mm × 101mm)
- XL (33" × 17" / 838mm × 432mm × 101mm)
- XXL (33" × 33" / 838mm × 838mm × 101mm)

**Shapeoko Pro:**
- Standard (16" × 16" / 406mm × 406mm × 114mm)
- XL (32" × 16" / 812mm × 406mm × 114mm)
- XXL (33" × 33" / 838mm × 838mm × 114mm)

**Shapeoko 3:**
- Standard (16" × 16" / 406mm × 406mm × 76mm)
- XL (32" × 16" / 812mm × 406mm × 76mm)
- XXL (33" × 33" / 838mm × 838mm × 76mm)

**Legacy:**
- Shapeoko 2 (approximate)
- Shapeoko 1 (approximate)

**Plus Custom:**
- Define any work area dimensions manually

#### ✅ Comprehensive Tool Library
**21 Carbide 3D imperial bits, plus two generic round-over bits**, with geometry and recommended feeds/speeds (`Resources/tools/carbide3d_tools.json`). Entries marked *unverified* are typical specifications that have not been checked against Carbide 3D's catalogue; check them before relying on them:

**Square End Mills:**
- #061 - 1/16" (fine detail)
- #112 - 1/16" flat end mill (*unverified*)
- #102 - 1/8" (detail work)
- #122 - listed as 3/16" in its description, but stored as a 1/32" (0.79 mm) cutter (*unverified*: the entry is inconsistent)
- #201 - 1/4" (most popular)

**Ball End Mills:**
- #101 - 1/8" ball nose (fine 3D finishing)
- #111 - 1/16" ball nose (very fine detail)
- #202 - 1/4" ball nose (3D contours)
- #202Z - 1/4" ZrN coated (extended life)

**V-Bits** (angles are the included angle stored in the library):
- #301 - 90° (wider carves, chamfers)
- #301Z - ZrN coated, stored as 60° (*unverified*: differs from #301's 90°)
- #302 - 60° (common for text)
- #321 - 30° (fine detail, *unverified*)

**Engraving:**
- #501 - 60° (fine line work)
- #502 - 40° (medium detail)

**Specialty:**
- #221 - 1/4" downcut spiral
- #222 - 1/4" upcut spiral
- #251 - 1/4" compression (plywood/MDF)
- #278 - 1/4" O-flute (plastics/aluminum)
- #601 - 90° chamfer mill
- Generic 1/8" and 1/4" radius round-over bits (RO-125, RO-250)
- #701 - 1" surfacing/fly cutter

All tools include complete geometry, ball radius for 3D operations, and FreeCAD shape mappings for proper CAM integration.

#### ✅ Machine Profile System
- **Profile Management**: Create, save, and switch between multiple machine configurations
- **Preset-based or Custom**: Choose from verified presets or enter custom dimensions
- **Persistent Storage**: Profiles are saved and remembered across sessions
- **Bounds Checking**: Automatic warnings when stock or toolpaths exceed machine capacity
- **Per-Profile Settings**: Configure post-processor arguments for each machine

#### ✅ Simplified Workflow Mode (Foundation)
- **Task-based Interface**: Step-by-step workflow panel (Design → Stock → Toolpaths → Preview → Export)
- **Mode Toggle**: Switch between simplified and full FreeCAD interface
- **Plain-language Labels**: User-friendly operation names
- **Integrated Workflow**: Complete guidance from design to G-code

#### ✅ Commands
- **New Shapeoko Project**: Create a new project (2D carving, 3D carving, V-carve), or add a Shapeoko job to the current document using the selected objects. Machine profile, stock, material and post-processor are all set here.
- **Manage Machine Profiles**: Create and edit machine configurations
- **Repair Shapeoko Jobs** (menu): fixes jobs in the open document whose stock is missing or invalid, or whose models include an empty sketch or zero-height box. The same repair runs automatically when a document finishes opening, with one Report-view line per repaired job. A new project does not use this path; it sets the stock directly and only logs `Created Shapeoko job...`.
- **V-Carve...**: Carbide Create Pro-style V-carving of text, sketches and SVG artwork. Pick a V-bit, optionally set a start depth and a max depth (flat areas cleared with an end mill), see the estimated depth and warnings before you click OK. To change a V-carve later, select one of its operations and run V-Carve... again. When the max depth is deeper than the V-bit's cone, **Stepped V walls** (on by default) keep the wall at the bit's angle all the way down: the end mill clears terraces one cone height behind the V-bit, the V-bit contours the wall level by level (inset by depth x tan(half angle) + tip radius, so it never gouges past the shape), and a finishing pass repeats the full-depth contour.
- **Flat-bottom V-Carve...**: the V-Carve wizard with Max depth and flat-area clearing already on
- **Chamfer / Round-over...**: bevel the top edge of closed shapes (part edge or hole edge) with a V-bit or chamfer mill, or round it with a round-over bit - size it by the width on top or by the depth, and the wizard shows the other
- **Texture...**: decorative texture across a shape - hand-tooled scoops or continuous wavy grooves, with a ball-end or V-bit (depth, row spacing and angle, scoop length or wavelength, randomness, repeatable seed). Select an existing Texture toolpath and run Texture again to edit it
- **3D Relief Wizard...**: turn closed shapes into 3D components (dome or round, taper, flat, ramp or angled, or **revolve** around the shape's centre with a round, cove, cone or ogee profile, or your own drawn open path as the profile), each with a height or angle and a base height, combined by **add**, **subtract** or **merge**. By default it carves only inside the shapes (leaving the stock top untouched around them) and makes the 3D Rough and 3D Finish toolpaths over those shapes only, so the Simulator shows the removal right away and the job is not a raster of the whole sheet. The result is the job's 3D model for 3D Rough / Finish.
- **3D Components...**: the list of components that make up the relief (Carbide Create Pro's component editor). Change a component's profile, height, angle, base or combine mode, move it up or down or delete it, and press Rebuild.
- **Text on Path...**: select a line, arc, circle or sketch and place text along it (each letter follows the curve); carve or pocket the letters with the usual wizards
- **Trace Image...**: turn a PNG / JPG / BMP logo into closed outline shapes (threshold, invert, despeckle, smoothing, width and position) for the pocket / V-carve / contour wizards
- **Draw toolbar** (Carbide Create "Create Vectors" style): **Rectangle** (square, round, chamfer or cove corners; position by any of 9 anchor points), **Circle**, **Ellipse**, **Polygon**, **Star**, **Polyline** (open or closed), **Arc**, **Add Text**, plus **Sketch** (new XY sketch on the stock top, opened in Sketcher) and **Edit Shape**. Each tool opens a side panel with exact, unit-aware values and a live preview in the 3D view; switch the view to Top and click-drag (or click twice) on the stock to place it, then fine-tune the numbers and press Create. Shapes are constrained Sketcher sketches at Z = 0, left selected so the next wizard (V-Carve, Pocket, Contour, 3D Relief) picks them up; double-click one to edit its dimensions.
  - Polyline: click each point, double-click or Enter finishes, click the first point to close, Backspace removes the last point. Arc: click start, end, then a point on the arc. Esc cancels the current gesture, then closes the panel.
- **Edit toolbar**: **Move**, **Rotate**, **Mirror** (adds a mirrored copy), **Align** (to each other or the stock), **Offset** (inside or outside, round or sharp corners; stays linked to its source), **Array** (grid), **Join** (close small gaps and chain lines into paths), **Boolean** (union, subtract, intersect closed shapes), **Weld** (merge overlapping shapes in one click), **Round / Chamfer Corners** (fillet or chamfer all, outside or inside corners of existing shapes) and **Edit Nodes** (drag the points of any shape in Sketcher; welds, booleans and imports are converted to an editable sketch first).
- **Select tool** (first Draw button): click a shape to select it, drag it to move it (toolpaths follow), arrow keys nudge. Drag on empty space for a **selection box**: left to right picks shapes fully inside, right to left picks every shape the box touches (Shift adds). **Snap to Objects** (on by default) pulls the dragged shapes onto other shapes' endpoints, midpoints and centres and the stock's corners and centre; **Snap to Grid** lands the selection's lower-left corner on a grid (**Snap Grid Size...** sets it). The status bar names the snap.
- **Align and distribute** (Edit toolbar): **Align Left / Centres / Right / Top / Centres / Bottom** line the selected shapes up on the selection's box (one shape lines up with the stock), **Distribute Horizontally / Vertically** spaces three or more shapes with equal gaps, **Centre in Stock** moves the selection to the middle of the stock. Each is one undo step.
- **Rest Machining...**: after a pocket or clearing with a big bit, select it (or the shapes) and pick a smaller bit: the new toolpath cuts only what the big bit could not reach - inside corners and narrow gaps. Uses FreeCAD CAM's own rest machining (everything earlier toolpaths in the job cleared is skipped), or works it out from one larger bit's size and stock to leave. The Pocket wizard also has a **Rest machining** checkbox.
- **V-Carve Inlay...**: select a design and set the V-bit, the **flat depth** of the pocket and the **glue gap**; the **male start depth** follows (flat depth minus glue gap, or type it). Creates the female pocket toolpaths on the design and the **mirrored male plug** toolpaths beside it (or in place, to cut on a separate board). Glue the plug in upside down and plane off what stands proud. Cut a test on scrap first.
- **Two-Sided Setup...**: choose the flip (left-to-right or top-to-bottom), and it drills two **alignment pin holes** on the flip line into the spoilboard, makes **mirrored side 2 copies** of the selected shapes, and marks the selected toolpaths as side 2. Cut side 1, flip the board onto dowels in the pin holes, click **Flip Side** and post side 2. Flip Side switches which side's toolpaths Post and Simulate use.
- **Dogbone Corners...**: select profile or pocket toolpaths and add **dogbone** or **T-bone** cuts in their inside corners, so square-cornered parts (tenons, box joints, panels) fit. Uses FreeCAD CAM's Dogbone dressup.
- **Setup Sheet...**: saves a printable sheet (HTML to print from the browser, or PDF) with the stock, work zero, material, every toolpath's bit, RPM, feeds, depth and estimated time, the bit change order and a checklist. Print it and keep it by the machine.
- **Export to Carbide Motion...** (Tools toolbar): saves one `.nc` file with all the job's toolpaths in order, ready for Carbide Motion: a header with the job, stock and zero, a comment for each toolpath and its bit, and M6 tool changes so Carbide Motion asks for each bit. Save it anywhere (Dropbox, a USB stick) to carry to the machine's computer; FreeShapeoko remembers the folder. If Carbide Motion is on this Mac it offers to open the file there.
- **Nest Parts...** (Edit toolbar): packs the selected parts onto the stock with a gap between parts, a margin and a rotation step, biggest first. **True shape** (default) follows each part's outline, so parts tuck into each other's notches and holes; **Bounding box** packs their boxes. Parts that don't fit are listed. Toolpaths made from the parts move and turn with them (Rotate does the same).
- **Simulate** (Carbide Create Pro's Simulate view): opens a docked panel and cuts a wood-coloured stock (colour and grain follow the job's material) in the 3D view as the toolpaths play. Tick or untick each toolpath to show or hide it (the picture and the time follow), click one to jump to where it starts, and the toolpath being cut is highlighted along with the current move and the bit. Play / pause, step one move back or forward, previous / next toolpath, a scrub bar and 1x-1000x speed. The list shows an **estimated run time per toolpath** and the **total** (cut moves at their feed rates, rapids at a configurable speed, dwells, plus an allowance for each bit change and spin-up). Flat, ball and V-bits are modelled as a height-map (no undercuts); acceleration is not, so real runs take longer. **Collision and gouge checks** run with the simulation and list each problem (click to jump to it; red dots mark it in the 3D view): rapids through uncut stock or skimming too low over it, cuts deeper than the bit's flutes, the shank in material, cuts below the stock bottom. The same checks warn when you Post and when a G-code file is loaded in Shapeoko Control (bits and stock come from the job when the cuts fit inside it). Safe clearance and bottom tolerance are settable; a **chipload check** also lists tool controllers whose feed (or plunge) is far from the feeds-and-speeds table for the job's material, router and bit (also a Post warning); the collet / holder is not modelled. **FreeCAD simulator...** in the panel still opens FreeCAD's own, G-code-exact CAM simulator.
- **Check for Updates** (last button on the FreeShapeoko toolbar, also in the FreeShapeoko menu): updates the add-on from inside FreeCAD, always from `main`. The dialog shows the version (e.g. `0.1.0 (main @ abc1234)`), the branch and commit you're on, how many commits on main you're behind and the incoming commit subjects. **Update Now** fast-forwards `main` (`git merge --ff-only`) and offers **Restart FreeCAD Now**. Local changes? You're warned and can stash them first (restore with `git stash pop`). If you're on another branch that is already included in main, the dialog offers to switch to main and pull; if that branch still has unmerged work, it leaves the files alone and says updates resume once the work is merged into main. FreeShapeoko also checks quietly when the workbench opens and every 4 hours: when new commits exist on main and this copy can take them, the button's icon gets a **red dot** and reads "Update available (N new)" - no popups. Turn that off with FreeShapeoko ▸ **Check for Updates Automatically**. New packages are installed with `pip install --user` only if `requirements.txt` changed. For a zip / Addon Manager copy without git, the dialog can download the GitHub zip of main (current files are backed up to `FreeShapeoko-backups` in FreeCAD's user folder first) or open the Addon Manager. The repository is public, so an HTTPS clone and the zip download work without a GitHub login (the updater talks to `origin/main` and does not store credentials). If you cloned with SSH, git still needs an SSH key, or switch the remote to HTTPS. FreeShapeoko ▸ About FreeShapeoko... shows the version and branch. The dialog also shows the latest version on `main` (read from `package.xml` there); an update is still offered whenever main has new commits, even if the version number did not change. The workbench prints its version in the Report view when it activates.

### Coming Soon

The roadmap items that can be built without a real machine are done; see [ROADMAP.md](ROADMAP.md) for the
status summary and the items left open on purpose (hardware verification, hosted services, closed formats).
Next: testing on real Shapeoko machines and fixing what that turns up.

## 📦 Installation

The repository is [public](https://github.com/joshuaadrian/freeshapeoko). You need [FreeCAD 1.1](https://www.freecad.org/downloads.php) (developed and tested on 1.1.4). More detail, including the symlink approach and first launch, is in the [install guide](https://joshuaadrian.github.io/freeshapeoko/install.html).

### Method 1: git clone into the Mod folder

Clone into a folder named `FreeShapeoko`. No GitHub login is needed over HTTPS.

#### macOS
```bash
cd ~/Library/Application\ Support/FreeCAD/v1-1/Mod
git clone https://github.com/joshuaadrian/freeshapeoko.git FreeShapeoko
```

FreeCAD 1.1 uses the versioned folder `v1-1`. If your `Mod` folder is elsewhere, in FreeCAD's Python console `App.getUserAppDataDir()` prints the user folder that holds it.

#### Windows
```bash
cd %APPDATA%\FreeCAD\v1-1\Mod
git clone https://github.com/joshuaadrian/freeshapeoko.git FreeShapeoko
```

#### Linux
```bash
cd ~/.local/share/FreeCAD/v1-1/Mod
git clone https://github.com/joshuaadrian/freeshapeoko.git FreeShapeoko
```

On some installs the folder is `~/.local/share/FreeCAD/Mod` or `~/.FreeCAD/Mod`; use the one `App.getUserAppDataDir()` shows. Restart FreeCAD after cloning.

### Method 2: Download ZIP

1. Download https://github.com/joshuaadrian/freeshapeoko/archive/refs/heads/main.zip
2. Unzip it. GitHub names the folder `freeshapeoko-main`.
3. Rename that folder to `FreeShapeoko` and move it into the `Mod` folder for your system (the same paths as in Method 1).
4. Restart FreeCAD.

A ZIP install has no `.git` folder, so the built-in updater can only download a fresh zip of `main` (it backs up your current files first).

### Method 3: FreeCAD Addon Manager (custom repository)

FreeShapeoko is not yet in the official Addon Manager catalogue, so you add the public repository yourself. In FreeCAD 1.1 the wording is as follows:

1. Open **Edit → Preferences** and select **Addon Manager**.
2. Under **Custom repositories**, click the add button. The dialog is titled **Custom Repository**.
3. Set **Repository URL** to `https://github.com/joshuaadrian/freeshapeoko` and **Branch** to `main`, then click OK and close Preferences.
4. Choose **Tools → Addon Manager**, search for "FreeShapeoko", click **Install**, then restart FreeCAD.

(The gear icon in the Addon Manager window itself does not open these preferences in FreeCAD 1.1.)

## 🚀 Quick Start

### Creating Your First Shapeoko Project

1. **Switch to FreeShapeoko workbench** from the workbench selector. In simplified mode, when no project is open, the start page offers **New Shapeoko Project** and **Open File**, plus recent files
2. **Click "New Shapeoko Project"** on the start page, or the second Tools-toolbar button (after Workflow Guide), or select it from the FreeShapeoko menu
3. **Choose your project type**:
   - **2D Carving Project**: For sketch-based designs, profile cuts, and pockets
   - **3D Carving Project**: For imported 3D models and surfacing operations
   - **V-Carve/Sign Project**: For text engraving and decorative V-bit carving
4. **Configure stock dimensions**: Set your material size (defaults to fit your machine). The new project shows a grid and X / Y rulers over the stock, counted from the work zero (X0 Y0); use **Grid & Rulers...** to hide or re-space them
5. **Begin your workflow**: the project is ready — draw a shape, import SVG/DXF, or import a 3D model; there is no follow-up prompt
6. **Configure your operations** in the Path workbench as usual
7. **Post-process** - the FreeShapeoko GRBL post-processor is already configured!

To add a job to a document you already have open, run **New Shapeoko Project** and choose **Add a job to the current document**. Selected objects become the job models; if nothing is selected, usable shapes already in the document are used.

### Managing Machine Profiles

**To create or edit profiles:**
1. Go to **FreeShapeoko → Manage Machine Profiles**
2. Click **New** to create a profile
3. Choose a preset model or enter custom dimensions
4. Set optional post-processor arguments
5. Save and set as active

**Profile features:**
- **Multiple profiles**: Save configurations for different machines
- **Override dimensions**: Start with a preset and adjust as needed
- **Bounds checking**: Automatic warnings when exceeding work area
- **Persistent storage**: Profiles saved across FreeCAD sessions

### Generating G-code

The post-processor is automatically configured when you create a Shapeoko job, but you can also set it manually:

1. Select your Path Job
2. In the properties panel, set:
   - **PostProcessor**: `freeshapeoko_grbl`
   - **PostProcessorArgs**: Configure options (see below)
   - **PostProcessorOutputFile**: Where to save the .nc file
3. Click **Post Process** in the Path toolbar

### Post-Processor Arguments

Configure the post-processor with these arguments:

```
--precision=4              Coordinate precision (default: 4 decimal places)
--metric                   Use metric units (mm) - default
--imperial                 Use imperial units (inches)
--safe-z=10                Safe Z height for rapid moves (default: 10mm or 0.4")
--spindle-wait=1.0         Spindle startup dwell time in seconds (default: 1.0)
--no-comments              Suppress operation comments
--no-line-numbers          Suppress line numbers (default)
```

**Example:**
```
--precision=3 --imperial --safe-z=0.5 --spindle-wait=2.0
```

## 🔖 Versions and releases

FreeShapeoko uses [Semantic Versioning](https://semver.org/). The version lives in `freeshapeoko_version.py`; `package.xml`, the docs, the README badge and `CHANGELOG.md` must match it (`tests/test_version.py` checks). Releases are git tags named `vX.Y.Z` with a GitHub release. The steps are in the [release process](https://joshuaadrian.github.io/freeshapeoko/release-process.html).

## 📖 Usage Guide

### Understanding the Post-Processor

The FreeShapeoko GRBL post-processor is designed specifically for GRBL-based controllers:

#### ✅ What It Does
- Outputs clean, GRBL-compliant G-code
- Handles tool changes safely for manual change workflows
- Adds appropriate safety moves and spindle control
- Respects GRBL limitations (no G43, expanded canned cycles)

#### ⚠️ Important Notes
- **Tool changes (M6)**: The post-processor inserts safe retract moves and spindle stop. Carbide Motion will pause for manual tool change.
- **Canned cycles**: If your operations use canned cycles (G81-G89), ensure FreeCAD expands them before post-processing. The post-processor will warn if it encounters them.
- **Tool length**: GRBL doesn't support G43 tool length compensation. Set your Z-zero relative to your tool for each job.
- **Origin**: G-code assumes you've zeroed X, Y, Z appropriately on your machine.

### Using Machine Presets

Machine presets define the work area for your Shapeoko model. When you create a new Shapeoko project or add a job to a document:

1. The correct work envelope is automatically set
2. Stock dimensions are initialized to fit your machine
3. The FreeShapeoko post-processor is selected

The 14 presets live in `machine_profiles.py` (`MACHINE_PRESETS`); pick one in Manage Machine Profiles or New Shapeoko Project, or enter a custom work area. (`Resources/presets/` holds a few reference JSON files that the add-on does not read.)

### Importing Tools

The tool library JSON (`Resources/tools/carbide3d_tools.json`) contains specifications for common Carbide 3D tools.

**To use in FreeCAD:**
1. Open FreeCAD's Tool Library editor (Path → Tool Library Manager)
2. Create tools manually using the specs in the JSON file
3. Or use the import utility (from Python console):
   ```python
   import sys
   sys.path.append('/path/to/FreeShapeoko')
   from Resources.tools import import_tools
   import_tools.list_available_tools()
   ```

**Note**: Full automatic import requires FreeCAD's Tool Library API and will be enhanced in future versions.

## 🧪 Testing

Comprehensive unit tests for all components:

```bash
# Run all tests
python3 tests/test_post_processor.py
python3 tests/test_machine_profiles.py

# Or use pytest
python -m pytest tests/ -v

# With coverage
python -m pytest tests/ -v --cov=post --cov=machine_profiles
```

**Lint**: CI runs `flake8 .` with the settings in `.flake8` and fails on any issue. Run it yourself with `pip install flake8==7.3.0 && flake8 .` before pushing.

**Post-Processor Tests** verify:
- Coordinate formatting and precision
- G-code command generation
- Argument parsing
- Safe tool change sequences
- GRBL compliance

**Machine Profile Tests** verify:
- Profile creation and serialization
- Preset loading and validation
- Bounds checking logic
- Persistent storage
- All Shapeoko model specifications

## 🛠️ Development

### Project Structure
```
FreeShapeoko/
├── Init.py, InitGui.py         # Workbench initialization (FreeCAD exec()s these)
├── freeshapeoko_version.py     # the version number (single source of truth)
├── freeshapeoko_path.py        # where the add-on lives (works under exec())
├── package.xml                 # Addon Manager metadata (version and date kept in sync by a test)
├── CHANGELOG.md                # release notes (Keep a Changelog)
├── README.md, ROADMAP.md, LICENSE
├── updater.py                  # update logic (git fetch / ff-only / zip fallback), version helpers
├── commands/                   # one module per command or wizard; __init__.py lists menus and toolbars
│   ├── new_project.py          # New Shapeoko Project (also the FreeShapeoko_NewJob alias)
│   ├── repair_jobs.py          # Repair Shapeoko Jobs
│   ├── *_wizard.py             # Pocket, Contour, Drilling, V-Carve, Inlay, Relief, 3D wizards
│   ├── draw_tools.py, select_tool.py, arrange_tools.py   # Draw and Edit toolbars
│   ├── simulate_panel.py, machine_panel.py               # Simulate and Shapeoko Control
│   └── update_command.py       # Check for Updates, About
├── cam_ops.py, vcarve.py, relief.py, inlay.py, nesting.py, dogbone.py, ...   # toolpath and geometry code
├── job_setup.py                # job and stock creation, repair of broken jobs
├── simulation.py, collisions.py, feed_check.py       # simulation and checks
├── carbide_motion.py, setup_sheet.py, tiling.py      # export and output
├── machine/                    # GRBL driver, probing, work zero (Shapeoko Control)
├── machine_profiles.py         # the 14 machine presets and profile storage
├── post/freeshapeoko_grbl_post.py   # the GRBL post-processor
├── Resources/                  # icons, stylesheets, tool library, presets
├── data/                       # materials and routers for feeds and speeds
├── docs/                       # the GitHub Pages site (plain HTML)
│   └── dev/                    # historical developer notes (not part of the site)
├── tools/stamp_docs_version.py # writes the version into the docs and README, builds docs/changelog.html
├── tests/                      # unit tests, offscreen GUI checks, fake GRBL controller
│   └── manual_full_workflow.py # manual end-to-end check (freecadcmd)
└── .github/workflows/test.yml  # CI (plain-Python tests and lint)
```

### Contributing

Contributions are welcome! Areas where help is needed:

1. **Testing**: Try the add-on with your Shapeoko and report issues
2. **Documentation**: Improve guides, add examples
3. **Tool Library**: Verify and expand Carbide 3D tool specs
4. **Post-Processor**: Test with different operations and G-code senders
5. **Features**: Implement items from the roadmap

## 📋 Requirements

- **FreeCAD**: 1.1 (developed and tested on 1.1.4; earlier versions are not supported)
- **Python**: 3.10 or 3.11 (FreeCAD 1.1.4 bundles 3.11; CI also compiles the code on 3.12)
- **Shapeoko CNC**: Any GRBL-based Carbide 3D Shapeoko or Nomad
- **G-code Sender**: Carbide Motion, gSender, CNCjs, or any GRBL-compatible sender

## ⚠️ Disclaimer

This software is provided as-is for educational and personal use. Always:
- **Verify G-code** before running on your machine
- **Test with air cuts** (Z raised) first
- **Use proper safety equipment** and follow CNC safety practices
- **Check tool paths** in simulation before cutting material
- **Understand your machine's limitations**

The authors are not responsible for any damage to equipment, material, or injury resulting from the use of this software.

## 📄 License

FreeShapeoko is licensed under **LGPL-2.1-or-later** to match FreeCAD's license.

This allows you to:
- Use the software for any purpose
- Study and modify the source code
- Distribute the software and your modifications
- Use it in proprietary software (with LGPL compliance)

See [LICENSE](LICENSE) for full terms.

## 🙏 Acknowledgments

- **FreeCAD Community**: For the excellent open-source CAD/CAM platform
- **Carbide 3D**: For publishing specifications and documentation for their machines
- **GRBL Project**: For the robust open-source CNC controller firmware
- **Path Workbench Contributors**: For FreeCAD's powerful CAM capabilities

## 🔗 Resources

- **FreeShapeoko docs**: https://joshuaadrian.github.io/freeshapeoko/
- **Repository**: https://github.com/joshuaadrian/freeshapeoko
- **FreeCAD**: https://www.freecad.org/
- **Carbide 3D**: https://carbide3d.com/
- **Carbide Motion**: https://carbide3d.com/carbidemotion/
- **GRBL**: https://github.com/grbl/grbl
- **FreeCAD Path Workbench**: https://wiki.freecad.org/Path_Workbench

## 📞 Support

- **Documentation**: https://joshuaadrian.github.io/freeshapeoko/
- **Repository**: https://github.com/joshuaadrian/freeshapeoko
- **Issues**: Report bugs and request features on [GitHub Issues](https://github.com/joshuaadrian/freeshapeoko/issues)
- **FreeCAD Forum**: Visit the [FreeCAD Forum Path section](https://forum.freecad.org/viewforum.php?f=15)

---

**Happy CNC machining! 🎉**
