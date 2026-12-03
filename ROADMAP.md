# FreeShapeoko Development Roadmap

This document outlines the planned features and development phases for FreeShapeoko, a FreeCAD workbench for enhanced Carbide 3D Shapeoko integration.

> **Versioning.** The phase names below (v0.1.0 to v0.5.0) were the original plan. Everything through phase 5
> that can be built without a real machine was finished before the first tagged release, so it all shipped
> together as **0.5.0** ([CHANGELOG.md](CHANGELOG.md)). From here the project follows
> [Semantic Versioning](https://semver.org/); 1.0.0 is reserved for the first release verified on a real
> Shapeoko. Release steps: [docs/release-process.html](https://joshuaadrian.github.io/freeshapeoko/release-process.html).

## 🎯 Vision

Bring the streamlined, Pro-level workflow of Carbide Create Pro to FreeCAD users, while leveraging FreeCAD's powerful parametric modeling and advanced CAM capabilities. All without forking FreeCAD.

## 🏁 Phase 1: Foundation (v0.1.0) ✅

**Status**: ✅ Complete

The first release establishes the core infrastructure:

### Completed Features
- ✅ FreeCAD Addon Manager compatible structure
- ✅ Workbench with toolbar and menu
- ✅ GRBL post-processor optimized for Carbide Motion
- ✅ **Complete Shapeoko model coverage** (1, 2, 3, Pro, 4, 5 Pro - all variants)
- ✅ **Machine profile system** with persistent storage
- ✅ **Custom machine dimensions** support
- ✅ **Bounds checking** with automatic warnings
- ✅ **Multiple saved profiles** per user
- ✅ **Per-profile post-processor configuration**
- ✅ Tool library with 21 Carbide 3D bits (including #111 1/16" ball nose) and two generic round-over bits
- ✅ **"New Shapeoko Project" command** with guided workflows (2D/3D/V-carve)
- ✅ "New Shapeoko Job" folded into "New Shapeoko Project" (add a job to the open document; `FreeShapeoko_NewJob` stays as an alias)
- ✅ "Manage Machine Profiles" command
- ✅ **Simplified workflow mode foundation** (task panel UI)
- ✅ Unit tests for post-processor, machine profiles, and new project
- ✅ GitHub Actions CI
- ✅ **Strict lint**: the code is flake8-clean (`flake8 .`, settings in `.flake8`) and the CI lint job fails on any issue (no more warn-only run); `tests/test_lint.py` guards both
- ✅ Comprehensive documentation

### Key Deliverables
- Users can create properly configured Shapeoko jobs in FreeCAD
- **New Project dialog** with guided workflows for common use cases
- **Support for all Shapeoko models** with verified dimensions
- **Machine profiles** with custom dimensions and persistent storage
- **Bounds checking** to prevent exceeding machine capacity
- **Simplified workflow UI foundation** for future guided operations
- G-code output is GRBL-compliant and Carbide Motion compatible
- Installation via manual or Addon Manager
- Tested codebase with CI (43 unit tests passing)

---

## 🔧 Phase 2: Enhanced Workflow & Post-Processing (v0.2.0)

**Target**: Q1 2027  
**Focus**: Complete simplified workflow and enhanced G-code generation

### Goals
- Real-world testing and feedback integration
- Enhanced post-processor features
- Better tool change workflows
- Improved error handling and validation

### Planned Features

#### Simplified Workflow Completion
- [x] **Complete task panel integration** ✅
  - [x] Proper docking in FreeCAD UI ✅ (opt-in: FreeShapeoko ▸ Wizards in Tasks Panel docks the Contour, Pocket, Drilling, V-Carve, Adaptive, Text, Relief, 3D and Tiled Post wizards in the Tasks panel with FreeCAD's OK/Cancel; falls back to the dialog when another task is open)
  - [x] Step highlighting and progress tracking ✅ (FreeShapeoko ▸ Workflow Guide: docked Carbide Create-style steps Job setup -> Design -> Toolpaths -> Simulate -> Save G-code -> Run, read live from the document; the current step is outlined, a progress bar counts finished steps, each step has one-click buttons for its tools)
  - [x] Context-sensitive help ✅ (a "?" on each step shows plain-language help; the help box follows the current step until you pick one)
  
- [x] **Toolbar visibility control** ✅
  - Hide/show non-Shapeoko toolbars in simplified mode
  - Quick toggle between simplified and expert modes
  - Remember mode preference per profile
  
- [x] **Import SVG/DXF wizard** ✅
  - Direct vector import with auto-setup
  - Preview and scaling
  - Convert to sketches or paths
  
- [x] **Stock size presets** ✅
  - Common material sizes (e.g., 12"×12"×0.75" plywood)
  - Quick stock setup from templates
  - Remember last used dimensions

#### Post-Processor Enhancements
- [x] **Advanced Carbide Motion integration** ✅
  - BitSetter support (--bitsetter flag adds M0 for tool measurement)
  - Option to omit M6 (--no-tool-change for single-tool jobs)
  - Better tool change pause handling
  
- [x] **G-code validation and simulation** ✅
  - Pre-flight checks before post-processing (bounds, empty ops, missing tools)
  - Catch common errors (exceeding work envelope, invalid feeds)
  - Post and save G-code command with validation
  
- [x] **Multiple sender support** ✅ (Post Settings presets: Carbide Motion, gSender, UGS, CNCjs, generic GRBL; not yet machine-tested on each)
  - Tested profiles for gSender, CNCjs, bCNC
  - Sender-specific optimizations
  - Configuration templates
  
- [x] **Advanced formatting options** ✅ (header note with placeholders, line numbers, comments on/off, decimals, return-home toggle; Post Settings ▸ Custom G-code: startup sequence + presets, footer + presets, per-tool blocks before/after each tool change matched by tool number or name; {job} {date} {time} {units} {safe_z} {tool_count} {tool} {tool_name} {tool_dia} {rpm} {feed} {plunge}; warnings for G91, G20/G21, M2/M30, spindle codes, offsets; conditional blocks: `#if` / `#elif` / `#else` / `#endif` lines in every block (like Carbide Create Pro's `if` in its JavaScript post) on first_tool, last_tool, tool_index, prev_tool, tool_changed, tool_type, tool_dia, rpm, metric, router, bitsetter, material ...; `post_template.py` evaluates them safely; a broken condition posts a comment instead of failing the job. Not verified against a real CC Pro post file)

#### User Experience
- [x] **Post-processor configuration UI** ✅ (Post Settings dialog, saved in preferences, used by Post & Save)
  - GUI dialog for setting arguments (instead of text string)
  - Save/load preset configurations
  - Per-machine profiles
  
- [x] **G-code review panel** ✅
  - Preview G-code before saving
  - Show line count, bounds, tools, and estimated time
  - Warn if exceeds machine capacity

### Success Criteria
- G-code tested on real Shapeoko machines with common operations
- Zero reported issues with Carbide Motion compatibility
- Positive feedback from early adopters
- Support for at least 2 additional senders

---

## 🎨 Phase 3: Pro-Style Operation Wizards (v0.3.0) ✅ built (awaiting real-machine testing)

**Target**: Q2 2027  
**Focus**: Simplified operation creation inspired by Carbide Create Pro

### Goals
- Reduce complexity for common operations
- Match Carbide Create Pro's ease of use
- Leverage FreeCAD's existing Path operations underneath

### Planned Features

#### V-Carve Wizard
- [x] **Single-line V-carve** ✅
  - Select sketch or vector paths
  - Auto-configure V-bit tool from Carbide library
  - Calculate optimal depth based on V-bit angle
  - Generate V-carve path operation
  
- [x] **Area V-carve** ✅
  - Select closed sketch regions or faces
  - Support for single-line and area V-carving
  - V-bit angle-aware depth calculation
  - Respect max depth constraints

- [x] **Carbide Create Pro-style V-Carve wizard** ✅ (one dialog; `vcarve.py` + `commands/vcarve_wizard.py`)
- [x] **Chamfer toolpath** ✅ (Carbide Create Pro's Chamfer: FreeShapeoko ▸ Chamfer... bevels the top edge of closed shapes with a V-bit or chamfer mill - width on the top surface, outside (part edge) or inside (hole / pocket edge), stepdown; the tip is set off the edge by its tip radius, depth = width / tan(half angle), widths the cone cannot reach are reduced with a warning; a Custom op, so Simulate / post / checks treat it like any toolpath)
- [x] **Text on a path** ✅ (Carbide Create Pro's text on curve: FreeShapeoko ▸ Text on Path... places each letter along a selected line, arc, circle or sketch, turned to its direction; position 0-100 % with centred / start / end alignment, distance from the path, extra letter spacing, other side; closed curves run clockwise so text stands upright outside the top of a circle; letters that run off an open path are reported; the result is a shape of filled letters for the V-carve / pocket wizards)
- [x] **Bitmap image trace** ✅ (Carbide Create Pro's Trace Image: FreeShapeoko ▸ Trace Image... reads PNG / JPG / BMP / GIF / TIFF (transparent = white, large images scaled to 1200 px), traces areas darker than a threshold (or the light ones with Invert) along pixel edges, drops specks, smooths with Douglas-Peucker (normal / fine / smooth) and scales to a width at an X/Y position; holes and islands nest; the dialog shows a live outline count and size. Limits: outlines follow the pixel grid, so low-resolution images give faceted curves; no colour separation or centre-line trace)
- [x] **Texture toolpath** ✅ (Carbide Create Pro's Texture: FreeShapeoko ▸ Texture... covers the selected closed shapes with rows of short ball-nose scoops - each dips to its depth along a half-sine and returns to the surface - rows at a spacing and angle, alternating direction; scoop length, depth and row position vary with Randomness; a seed makes the pattern repeatable; the bit stays inside the outline (inset by its radius); a Custom op that simulates and posts like any toolpath. Limits: straight rows only (no wave / spiral styles))
  - V-bit picker from the Carbide library with angle, tip and V reach; feeds prefilled from material + router with dial hint; inch/mm fields
  - Closed shapes (sketches, text, SVG paths, faces; holes/islands across separate SVG paths) V-carved, open lines engraved
  - Start depth, optional Max depth with "Clear flat areas" (end-mill floor + capped V-carve detail + smooth V-bit wall passes); Flat-bottom V-Carve opens this wizard preset
  - Depth per pass, accuracy presets (FreeCAD Discretize / Colinear), optional finishing pass
  - Live info line: widest feature, full V depth vs bit reach, flat areas, stock-thickness warning
  - Remembers last settings; select a wizard-made op and run the wizard again to edit and rebuild it in place

#### Pocket Wizard
- [x] **Intelligent pocket creation** ✅
  - Select face or sketch
  - Auto-detect inside vs. outside
  - Choose tool from library (or suggest best)
  - Configure depth, stepdown, stepover, finish pass
  
- [x] **Strategy templates** ✅
  - Clearing with stepover percentage
  - Optional finish pass with offset
  - Material-specific defaults from tool library

#### Contour Wizard
- [x] **Profile cutting simplified** ✅
  - Select edge or sketch
  - Inside/outside/on-line
  - Depth, stepdown, feeds from tool library
  - Tab placement for cutouts (via Path dressup)

#### Drilling Wizard
- [x] **Hole operations** ✅
  - Select holes from sketch circles
  - Peck drilling for deep holes
  - Dwell option for chip clearing
  - Tool selection from library

#### Added beyond the original plan ✅
- [x] **Rough / Adaptive Clear wizard** (Adaptive clearing, stock to leave, optional rest pass)
- [x] **Flat-bottom V-carve** (flat endmill floor + smooth V-bit contour wall passes)
- [x] **Add Text** (ShapeString on the stock top for V-carve / pocket)
- [x] **Contour Offset field** (Profile OffsetExtra, unit-aware)
- [x] **Dressups (Tags, Dogbone ...) in jobs** ✅ (a dressup uses its base operation's tool controller, so it is no longer pruned; the wrapped base op is posted / simulated / checked once, via the dressup)
- [x] **Simulate** (docked Carbide Create Pro-style Simulate panel: material-removal preview on a wood-coloured stock, per-toolpath show/hide + step highlighting, play / step / scrub, estimated run time per toolpath and in total; the FreeCAD CAM simulator is one button away). Verified headless and offscreen (Coin scene graph, controller, panel logic); real-window rendering, playback smoothness and estimate accuracy against a real run are not verified
- [x] **Router dial hint** in every wizard and in posted G-code
- [x] **Draw + Edit toolbars** (Carbide Create "Design" tab style: Rectangle with corner types and 9 anchors, Circle, Ellipse, Polygon, Star, Polyline, Arc as constrained Sketcher sketches at Z=0; side panel with exact unit-aware values, live 3D preview, click-drag / click-click placement in Top view; Sketch + Edit Shape; Move, Rotate, Mirror, Align, Offset, Array, Join, Boolean. Headless tests plus an offscreen GUI check incl. synthetic Coin mouse events; real-mouse use, navigation-style interaction and Group are not verified/done)
- [x] **3D Relief wizard** (closed shapes → dome / taper / flat / ramp solid in the stock, Add / Subtract / Merge, preview, optional 3D Rough + Finish)

### Implementation Strategy
- Wizards create standard FreeCAD Path operations under the hood
- Operations remain editable using native Path tools
- No proprietary operation types
- Save wizard parameters as operation metadata for re-editing

### Success Criteria
- Create a simple V-carve job in < 1 minute
- Pocket operation in < 30 seconds
- User testing shows 50%+ time savings vs. manual operation creation
- Generated operations match Carbide Create Pro quality

---

## 🌐 Phase 4: 3D Surfacing Operations (v0.4.0)

**Target**: Q3 2027  
**Focus**: Advanced 3D machining with Shapeoko-optimized strategies

### Goals
- High-quality 3D surfacing on Shapeoko
- Leverage FreeCAD's 3D Path operations
- Optimize for hobby CNC capabilities
- Material-specific strategies

### Planned Features

#### 3D Rough Wizard
- [x] **Adaptive roughing** ✅ (3D Rough Wizard: model-aware Adaptive, stock to leave, deeper default stepdown)
  - Analyze 3D model geometry
  - Select roughing tool from library
  - Calculate optimal stepover/stepdown
  - Leave stock for finishing
  - Avoid air cutting
  
- [x] **Strategy selection** ✅ (3D Rough: Adaptive or Raster layers via OpenCamLib; 3D Finish: Surface raster or Waterline. OCL Waterline only traces one contour per layer, so it is offered for finishing, not roughing)
  - Adaptive (Shapeoko's strength)
  - Waterline (for certain geometries)
  - Raster (simple but effective)
  - Material-specific defaults

#### 3D Finish Wizard
- [x] **High-quality finishing** ✅ (3D Finish Wizard: Surface drop-cutter raster or Waterline via OpenCamLib; contour fallback without it)
  - Select ball end mill
  - Calculate stepover for desired surface quality
  - Multi-axis strategies (3+2, full 3D) — not planned yet (3-axis only)
  - Optimize for Shapeoko's rigidity
  
- [x] **Quality presets** ✅ (3D Finish: Draft/Normal/Fine set stepover, sample interval and contour spacing; scallop height shown live. No Ultra or rendered finish preview yet)
  - Fast/Normal/Fine/Ultra (time vs. quality tradeoff)
  - Preview expected surface finish
  - Scallop height calculation

#### Material Library Integration
- [x] **Material-specific parameters** ✅ (data/materials.json + data/routers.json: feeds, speeds and router dial per material/bit; chosen in New Project)
  - Wood species (hardwood, softwood, plywood, MDF)
  - Plastics (acrylic, HDPE, etc.)
  - Soft metals (aluminum, brass)
  - Recommended tools, feeds, speeds per material

### Advanced Features
- [x] **Rest machining** ✅ (2D: Rough / Adaptive Clear rest pass cuts only what the roughing bit left)
  - Automatically avoid already-cleared areas
  - Multi-tool strategies (large roughing, small detail)
  
- [x] **Undercut detection** ✅ (downward-facing faces above the part's bottom are flagged in red in both 3D wizards; no automatic reorientation)
  - Warn about unreachable geometry
  - Suggest tool changes or reorientation

### Success Criteria
- Successfully machine test 3D models on Shapeoko
- Surface finish comparable to Carbide Create Pro
- Reasonable machining times (not over-conservative)
- No machine stalling or excessive deflection

---

## 🕹️ Phase 5: Machine Control (v0.5.0)

**Target**: Q4 2027  
**Focus**: Direct machine control from FreeCAD

⚠️ **Important**: This phase requires careful planning around licensing and architecture. Direct machine control functionality will borrow ideas from open-source projects like gSender and CNCjs, with strict respect for their licenses.

### Goals
- Control Shapeoko directly from FreeCAD
- Eliminate need to export G-code and open separate sender
- Integrated probing and tool management
- Safe, tested machine control

### Planned Features

#### Basic Machine Control
Built: **Shapeoko Control** panel (toolbar/menu, and "Send to Machine" after Post & Save) on a
GRBL 1.1 driver in `machine/` (pyserial). Tested against `tests/fake_grbl.py` only; not yet run on
a real Shapeoko.

- [x] **Connection management**
  - Serial/USB connection to GRBL controller (115200, wake + soft-reset, banner check)
  - Auto-detect Shapeoko (/dev/cu.usbmodem*, /dev/cu.usbserial* listed first)
  - Connection status and health monitoring (5 Hz status, "no response" warning, state badge)
  
- [x] **Manual jogging**
  - X, Y, Z axis controls ($J= jogging, disabled while a job runs)
  - Configurable jog distances (0.1/1/10 mm or 0.01/0.1/0.5 in) and speeds
  - Keyboard shortcuts (arrows, Page Up/Down)
  - Continuous vs. incremental jogging (continuous needs homing; stops short of soft limits, jog cancel on release)

#### Probing and Zeroing
- [x] **Touch probe workflows**
  - BitZero integration (V2 XYZ corner probe via the bore)
  - Surface probing (Z-only, BitZero V2 or custom touch plate)
  - Edge finding (BitZero V2 X/Y only)
  - Center finding (holes/bores; outside of round stock not yet)
  
- [x] **Work coordinate systems**
  - [x] Set G54-G59 (select active WCS, zero buttons use G10 L20 P0)
  - [x] Save/load zero positions (named, per G54-G59, stored in machine coordinates; restore XY or XYZ with G10 L2; needs homing)
  - [x] Preview work envelope relative to machine (3D view: machine travel box at the current zero, red when the loaded job's extents do not fit; job bounds also checked against the soft limits)

#### Tool Management
- [x] **Tool change sequences**
  - Safe retract and pause (M6 / tool-change M0 intercepted: spindle off, raise Z, prompt)
  - Tool length measurement (BitSetter, Carbide-style: reference + difference applied to work Z)
  - Tool offset management (per-session BitSetter reference)
  - Tool touch-off wizard (re-zero Z with the probe during the tool-change pause)

- [x] **Machine accessories (per machine profile; Post Settings, New Project, Manage Profiles, Shapeoko Control)**
  - [x] BitSetter installed: post keeps M6 T# for the Carbide Motion / gSender BitSetter cycle; Shapeoko Control measures the first bit before the run, parks at the BitSetter (or front centre / in place) at each M6, re-measures and shifts work Z by the length difference
  - [x] BitSetter location (confirmed by jogging, "Move near default" pre-positions front-right) and fast/slow probe feeds configurable
  - [x] BitRunner installed: M3 S + spin-up dwell (G4 P, default 3 s) after each tool change, M5 before each change and at the end; panel shows router state, "Router off (M5)", M5 forced on stop/abort
  - [x] No BitRunner: router-dial comment + M0 prompts to switch the router on/off by hand
  - [ ] ⛔ Verified on a real BitSetter / BitRunner - **needs hardware**: development and tests use the fake GRBL controller only (never a real machine); everything above is tested against it. Owners should try the first runs with the spindle off and a hand on the stop

#### Job Running
- [x] **G-code execution**
  - Load job from FreeCAD Path (last Post & Save file, or open any .nc/.gcode)
  - Run/Pause/Stop controls (+ GRBL check-mode dry run)
  - Real-time position display
  - Progress tracking (lines, elapsed, ETA)
  
- [x] **Safety features**
  - Feed rate override
  - Spindle speed override (and rapid override)
  - Emergency stop (software stop: feed hold, reset, M5, raise Z; use the power switch for a real E-stop)
  - Soft limit warnings (job extents vs. profile bed size and $130-$132 at the current zero)

#### Monitoring
- [x] **Live job status**
  - [x] Current position (machine and work coordinates)
  - [x] Feed rate and spindle speed
  - [x] Estimated time remaining
  - [x] 3D toolpath preview with current position (bit cone at the live work position in the 3D view, over the job's own toolpaths)
  
- [x] **State display**
  - [x] GRBL state (Idle, Run, Hold, Alarm) with alarm/error text
  - [x] Buffer fill (when $10 reports it)
  - [x] Modal G-code state ($G shown in plain words under the DRO, refreshed after zeroing, WCS changes and jobs; warns about G20 / G91 / G93; WCS box follows the machine)

### Implementation Notes
- **Licensing**: Will use MIT or BSD-licensed communication libraries
- **Inspiration sources**: gSender (GPL-3.0), CNCjs (MIT), bCNC (GPL-2.0)
- **Strategy**: Implement from scratch with clean-room design, or contribute to/integrate existing MIT-licensed libraries
- **Safety first**: Extensive testing before release, clear warnings about alpha/beta status

### Success Criteria
- Successfully jog machine on all axes
- Complete probe cycle with BitZero
- Run simple 2D job end-to-end from FreeCAD
- No machine crashes or unexpected movements
- Community testing on multiple Shapeoko models

---

## 🔮 Phase 6: Advanced Features (v1.0.0+)

**Target**: 2028  
**Focus**: Polish, optimization, and advanced users

### Ideas for Future Development

#### Simulation and Verification
- [x] Material removal simulation ✅ (`simulation.py`: numpy height-map stamped with flat / ball / V-bit profiles along every feed move, in run order; undercuts, tool deflection and machine acceleration are not modelled)
- [x] Collision / gouge detection ✅ (`collisions.py`: rapids through uncut stock (error), sideways rapids lower than a safe clearance over uncut stock (warning), cuts deeper than the bit's flute length (warning), shank in stock above the flutes (error, e.g. #061 on a 1/8" shank), cuts below the stock bottom beyond a tolerance (error). Shown in the Simulate panel with red markers and click-to-jump, in the Post preflight, and in Send to Machine's job warnings (G-code checked with the job's bits by tool number). Collet / holder and the fixtures are not modelled; the tool-length limit is not checked)
- [x] Feed rate optimization: **chipload check** (`feed_check.py`: each tool controller's feed / (rpm x flutes) against the feeds-and-speeds table for the job's material, router and bit - rubbing below 50%, heavy load above 160%, plunge above 160% - shown in Simulate's list and in Post preflight; advice only) and **adaptive corner feed** (`corner_feed.py`, Post Settings > Adaptive corner feed, off by default: the last / first N mm around corners sharper than an angle and arcs tighter than a radius run at a set % of the feed; lines are split, long arcs into a corner are left alone; the post, Simulate's run-time estimate and the chipload check - corner rubbing - all use it). Real-time (machine-side) optimisation not done

#### Cloud and Collaboration
- [x] Share machine profiles and tool libraries ✅ (FreeShapeoko ▸ Tools & Sharing: a custom tool table - part number, name, type, diameter, flutes, flute length, shank, angle - that joins the Carbide 3D library in every wizard (yours win on the same part number); Export / Import writes or merges one .fsbundle file with machine profiles, custom tools and post settings; same-name profiles and tools are kept unless you tick replace)
- [ ] ⛔ Cloud-based job management - **not planned**: needs a hosted server, accounts and storage outside an add-on; jobs are plain .FCStd + G-code files that already work with any sync folder (iCloud, Dropbox, Git), and Tools & Sharing bundles move settings between computers
- [ ] ⛔ Community tool library with verified feeds/speeds - **not planned**: a shared, moderated library needs a server and someone to verify submissions on real machines. Instead: the Carbide 3D library ships with the add-on, your own bits live in Tools & Sharing and can be exported / imported as .fsbundle files to share

#### Advanced CAM
- [x] 4th axis support (rotary) ✅ wrapped jobs like Carbide Create Pro / VCarve (FreeShapeoko ▸ Rotary Setup: stock diameter + length, rotation along X or Y, output as an A axis or as the wrapped axis' own letter for a rotary on the Y motor port, Z zero at the rotation centre or the stock top; the job's stock becomes the unrolled cylinder, toolpaths are made flat, the post turns the wrapped coordinate into degrees with arcs and drill cycles as short lines and feeds scaled to the surface speed; Safe Z and Return home follow; Simulate draws the stock, toolpaths, current move and bit wrapped round the cylinder - with a toggle back to the flat layout; collision checks of G-code with A words / the rotary header are skipped). Headless tests and an offscreen GUI check only: **not run on any rotary**; inch jobs post rotary files in mm (G21) so degrees and feeds are never unit-converted; A direction sign, steps-per-degree setup are not verified
- [x] Tiled machining (larger-than-bed projects) ✅ (Tiled Post: splits posted G-code into Y bands, X bands or an X×Y grid with overlap, one file per tile, each headed with which axis to re-zero; registration pins not done)
- [ ] ⛔ Vectric V-carve import/compatibility - **not feasible**: .crv / .crv3d are closed, undocumented binary formats. Workaround: export vectors from VCarve as DXF / SVG and use Import Artwork; the V-Carve wizards rebuild the toolpaths

#### Integration
- [x] Carbide Create file import ✅ (File ▸ Import Carbide Create (.c2d)... and File ▸ Open: `c2d.py` reads V6 JSON files - checked against real files - and V7 SQLite files - best-effort, not verified against a real V7 file; imports stock size, every vector as lines + cubic Béziers, and contour (inside/outside/on), pocket and V-carve toolpaths as operations with the file's bit (by Carbide 3D part number, nearest bit otherwise), depths, stepdown and feeds. Contour tabs come in as a Tag dressup (width and height from the file, each tab at its `tab_u` arc-length position on the shape - checked against a real file where 21 copies of an outline get tabs at the same relative spots - then moved onto the final-depth path; the wrapped op leaves the job's list; a tab that does not land is reported). Not imported: drilling/engraving toolpaths, text objects, G-code-only data; all listed in the import report)
- [x] **Update from inside FreeCAD** ✅ (FreeShapeoko ▸ Check for Updates...: `updater.py` fetches origin/main only, shows branch / commit / commits on main not in HEAD / incoming subjects, stashes local changes on request, fast-forwards main, offers a restart; a development branch with unmerged commits is left alone (no badge, no downgrade) and a merged branch can switch to main and pull; zip of main + Addon Manager fallback for non-git installs, `pip install --user` only when requirements.txt changed; a quiet check on activation and every 4 hours puts a red dot + "Update available (N new)" on the toolbar button when main has safe updates, toggle in the menu. Tested against a temporary bare repo and offscreen; the real-window look of the dot, the restart relaunch and SSH access from the GUI app are not verified)
- [x] DXF/SVG import with auto-setup ✅ (Import SVG/DXF wizard)
- [ ] ⛔ Integration with other FreeCAD workbenches - **too vague to act on**: FreeShapeoko already works on any shape from Part, Sketcher, Draft (SVG/DXF) and PartDesign and creates standard CAM operations, so CAM-workbench tools (dressups, the CAM simulator) keep working. Concrete requests (a named workbench + what should happen) are welcome as issues

#### Machine Optimization
- [ ] ⛔ Vibration analysis and feed optimization - **needs sensors**: chatter / vibration needs an accelerometer or microphone on the machine; nothing on a stock Shapeoko reports it. Software-side feed optimisation is done: adaptive corner feed, adaptive feed by load, chipload check
- [x] Adaptive feed rates based on load ✅ (Post Settings ▸ Adaptive feed by load: the job is replayed on Simulate's stock model and every ~2 mm of cut gets a feed from the bit's radial engagement - sqrt(nominal / engagement), clamped to slowest/fastest, 5 % steps - so full slots slow down and light finishing passes / air speed up; earlier operations' cuts are remembered; Simulate's run time uses the same feeds. Limits: radial engagement only (depth of cut is not part of the load), ~1 mm height-map resolution, off for rotary jobs)
- [x] Tool wear tracking ✅ (FreeShapeoko ▸ Tool Wear: cutting time and distance per bit - only moves below the stock top, entry moves clipped - recorded automatically when a job finishes in Shapeoko Control or from a G-code file you ran in another sender; bits are matched by Carbide 3D part number or name from the post's TC comments; optional life in cutting minutes with warnings at 80% / 100% in the dialog, the Shapeoko Control log and Save G-code preflight; reset / forget per bit)

#### Carbide Create Pro parity, round 2 (December 2026)
- [x] **Select tool upgrades** ✅ (drag on empty space for a selection box - left to right selects shapes fully inside (window), right to left the shapes it touches (crossing), Shift adds; while dragging, shapes snap to other shapes' endpoints, midpoints and centres and to the stock's corners / edge midpoints / centre (Snap to Objects, on by default) and the selection's lower-left corner snaps to a grid (Snap to Grid, off by default, Snap Grid Size...); one-click Align Left / Centres / Right / Top / Centres / Bottom (a single shape aligns to the stock), Distribute Horizontally / Vertically (equal gaps, 3+ shapes) and Centre in Stock on the Edit toolbar - each one undo step, toolpaths follow. `snapping.py`, `arrange.py`; headless tests + offscreen GUI check with synthetic Coin events)
- [x] **Rest machining** ✅ (Tools ▸ Rest Machining...: select the earlier pocket / clearing (or the shapes), pick a smaller bit; default method is FreeCAD CAM's own rest machining - a 2D pocket with UseRestMachining that subtracts what every earlier toolpath in the job cleared; second method works it out from one larger bit's size and stock to leave (Adaptive with finishing profile). The Pocket wizard has a 'Rest machining' checkbox too. `cam_ops.create_rest_pocket`; headless tests check the rest pass skips the cleared middle, reaches the corners and cuts < 60% of a full small-bit pocket)
- [x] **V-carve inlays** ✅ (Tools ▸ V-Carve Inlay...: one design -> female pocket (V-carve with flat bottom at the flat depth) and male plug (design mirrored left-right, the area around it V-carved from the male start depth to the male depth with the same bit); start depth = flat depth - glue gap (edit either), the dialog shows where the plug top sits and how far it stands proud; male beside the design on the same stock or in place for a separate board, warns when it doesn't fit; refuses depths beyond the V-bit's reach. `inlay.py`. Also fixed: flat-bottom V-carve wall passes with a start depth rapided down to 1 mm above the start depth - now only to 1 mm above the stock top. Not cut on a real machine: test the fit on scrap first)
- [x] **Two-sided jobs** ✅ (Tools ▸ Two-Sided Setup...: flip left-to-right or top-to-bottom; two alignment pin holes on the flip line (pecked, or helixed when the dowel is bigger than the bit) through the stock into the spoilboard, warns if they hit the design; mirrored 'Side 2' copies of the selected shapes in their own folder; selected toolpaths marked side 2. Tools ▸ Flip Side switches which side's toolpaths are active, so Post / Simulate do one side at a time (pins go with both). `two_sided.py`; headless tests check flip maths, pin symmetry, pin depth and that inactive side toolpaths post nothing)
- [x] **Dogbone / T-bone corners** ✅ (Tools ▸ Dogbone Corners...: select profile / pocket toolpaths, pick dogbone (diagonal) or T-bone (horizontal, vertical, long edge, short edge) and the cut length (just enough to reach the corner, tool radius, or custom); wraps FreeCAD CAM's own Dogbone dressup, which takes the toolpath's place like Tabs do; one undo step. `dogbone.py`; headless tests check the bit's edge reaches every inside corner of an inside profile and a pocket, T-bones run into the end wall only, and an outside rectangle gets no bones)
- [x] **Printable setup sheet** ✅ (Tools ▸ Setup Sheet...: one HTML page (opens in the browser to print) or a PDF - job, document, date, stock size, material, work zero in words (e.g. front-left corner, Z0 on top of the stock), per toolpath in run order the type, bit (number, name, diameter), RPM, feed / plunge, depth range, side for two-sided jobs and estimated time, the bit change order with the toolpaths each bit cuts, total time (cutting + bit changes / spin-up from the Simulate settings) and a before-you-start checklist; in the display units. `setup_sheet.py`; headless tests check the toolpath rows, depths, bit change grouping, times, skipped inactive toolpaths and HTML escaping; the GUI check writes HTML and PDF)
- [x] **Nesting** ✅ (Edit ▸ Nest Parts...: packs the selected parts (all shapes when nothing is selected) onto the stock by their tight outline boxes - MaxRects best-short-side-fit, biggest first - with a gap between parts, a margin from the stock edge and a rotation step (90°, 45°, 15°, 180° or none; the turn that gives the smallest box wins, no turn when it makes no difference); parts that don't fit are listed and left in place; one undo step; toolpaths follow parts that only move. `nesting.py`; tests check no overlaps with the gap, everything inside the margin, rotation used only when needed, misfits reported and undo. Box nesting, not true-shape: odd shapes keep their box's spacing)
- [x] **Export to Carbide Motion** ✅ (Tools ▸ Export to Carbide Motion... - a toolbar button like Carbide Create's: one .nc file with every toolpath in run order, posted with the Carbide Motion sender settings, a header with the job, design file, stock (stockMin / stockMax / STOCK/BLOCK), work zero, material and the toolpath list, a (Toolpath:) and (Bit:) comment for each toolpath and a (TOOL/MILL,...) line before each M6 T# so Carbide Motion prompts for every bit; all comments in parentheses. Save As to any folder (Dropbox, a USB stick ...), the last folder is remembered; then it offers to open the file in Carbide Motion (open -a) when the app is on this Mac, and skips that cleanly when it isn't. `carbide_motion.py`; tests use a fake opener and never launch the app)
- [x] **True-shape nesting** ✅ (Nest Parts... now nests by each part's real outline by default: parts are rasterised (about 1 mm cells, at most 150k), grown by the gap and placed bottom-left-fill, biggest first, at the turn that sits lowest / leftmost; FFT collision maps (numpy) keep 50 parts on a 4 x 2 ft sheet to a couple of seconds. Parts sit in each other's notches and holes; 'Bounding box' mode is still there. Tests: two right triangles pair up where their boxes can't, circles keep the true gap, 50 mixed parts < 30 s with every true gap >= the setting)
- [x] **Toolpaths follow rotated parts** ✅ (when Nest Parts or Edit ▸ Rotate turns a shape, what was made from it turns too: the hidden face copies pockets / profiles / V-carves / Adaptive cut (they rebuild on recompute), custom G-code - flat V-carve walls, chamfers, textures, inlay walls - rotated point by point with arc I / J turned as vectors, and tab positions; nesting matches every part's toolpaths before anything moves, so parts landing on each other's old spots can't steal toolpaths; one undo step. `select_move.rotate_objects` / `rotate_gcode`; tests rotate a pocket, a profile with tabs and a chamfer and undo it, and nest a part that has to lie down)

---

### Status summary (December 2026)

Everything on this roadmap that can be built and tested without a real machine is done (✅ items above).
The ⛔ items are left open on purpose, each with the reason: they need hardware (BitSetter / BitRunner,
vibration sensors), a hosted service (cloud jobs, community library), a closed file format (Vectric .crv) or a
concrete request (other workbenches). Carbide Create Pro parity extras added beyond the original list: Workflow
Guide, Tools & Sharing, Tool Wear, adaptive feed by load, Chamfer, Text on Path, Trace Image and Texture.
Real-machine verification is the main open item: all machine features are tested against the fake GRBL
controller only.

---

## 🧭 Guiding Principles

Throughout all phases, FreeShapeoko development follows these principles:

### 1. **No FreeCAD Fork**
- Always a workbench/add-on, never a fork
- Use FreeCAD's native Path operations
- Contribute improvements upstream when possible

### 2. **Shapeoko-Focused**
- Optimize for Carbide 3D machines first
- Support Nomad where it makes sense
- Generic GRBL as a secondary goal

### 3. **Open Source**
- LGPL-2.1-or-later to match FreeCAD
- Respect licenses of inspirational projects
- Encourage community contributions

### 4. **User-Friendly**
- Simplify common operations
- Match Carbide Create Pro's ease of use
- Don't sacrifice FreeCAD's power

### 5. **Safety First**
- Validate G-code thoroughly
- Clear warnings and documentation
- Conservative defaults, expert overrides

### 6. **Testing and Quality**
- Comprehensive test coverage
- Real-world machine testing
- CI/CD for every commit

---

## 🤝 Contributing

Want to help build the future of FreeShapeoko?

### High-Priority Needs
1. **Testing**: Try the latest release on your Shapeoko and report results
2. **Tool Library**: Verify and expand Carbide 3D tool specifications
3. **Documentation**: Write tutorials, create example projects
4. **Code Review**: Review post-processor and wizard code
5. **Feature Development**: Pick an item from Phase 2 or 3

### How to Contribute
- Open issues for bugs or feature requests
- Submit pull requests with improvements
- Share your machined projects and results
- Participate in design discussions

---

## 📊 Success Metrics

How we'll measure FreeShapeoko's success:

- **Adoption**: Active users, downloads, GitHub stars
- **Quality**: Issues/bugs reported and resolved
- **Community**: Contributors, forum activity, shared projects
- **Real-world use**: Projects machined successfully with FreeShapeoko
- **Comparison**: Time savings vs. manual Path setup, quality vs. Carbide Create Pro

---

## 📅 Release Schedule (Tentative)

| Version | Target Date | Focus |
|---------|------------|-------|
| v0.5.0 | Dec 2026 | First tagged release: phases 1 to 5 built and tested against FreeCAD 1.1.4 and a fake GRBL controller ✅ |
| v0.5.x | as needed | Fixes, mostly from real-machine testing |
| v0.6.0 and on | 2027 | New features (Carbide Create Pro parity extras and anything real-machine testing asks for) |
| v1.0.0 | after real-machine verification | Stable release |

**Note**: Dates are estimates and subject to change based on community feedback, development resources, and testing results.

---

## 💬 Feedback

This roadmap is a living document. Your input shapes FreeShapeoko's future!

- **Disagree with priorities?** Open an issue
- **Have a killer feature idea?** Start a discussion
- **Want to influence direction?** Contribute code or testing

Together we can build the best open-source CAM workflow for Shapeoko users! 🚀
