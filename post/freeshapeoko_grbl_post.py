"""
FreeShapeoko GRBL Post-Processor for FreeCAD Path

Generates GRBL-compliant G-code for Carbide 3D Shapeoko CNC machines.
Optimized for Carbide Motion and other GRBL-based senders.

Key features:
- No unsupported G-codes (no G43, no canned cycles)
- Safe M6 tool change handling for Carbide Motion
- Configurable metric/imperial units
- Safe Z-height moves at start/end
- Proper spindle on/off with optional dwell
- Clean formatting and configurable precision

Usage in FreeCAD:
1. Set job's PostProcessor to "freeshapeoko_grbl"
2. Configure PostProcessorArgs as needed
3. Post-process your job

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import FreeCAD as App
import Path
import argparse
import datetime

try:                                   # conditional blocks (#if / #elif / #else / #endif), see post_template.py
    import post_template
except ImportError:
    try:
        import os as _os
        import sys as _sys
        _root = _os.path.dirname(_os.path.dirname(_os.path.realpath(__file__)))
        if _root not in _sys.path:
            _sys.path.insert(0, _root)
        import post_template
    except Exception:
        post_template = None

try:                                   # rotary (wrapped) jobs, see rotary.py
    import rotary as _rotary
except Exception:
    _rotary = None

try:                                   # load-based adaptive feed, see load_feed.py
    import load_feed as _load_feed
except Exception:
    _load_feed = None

try:                                   # adaptive corner feed, see corner_feed.py
    import corner_feed as _corner_feed
except Exception:
    _corner_feed = None

# Import PostUtils - FreeCAD 1.x vs 0.21 compatibility
try:
    # FreeCAD 1.x
    from Path.Post import Utils as PostUtils
except (ImportError, AttributeError):
    # FreeCAD 0.21
    from PathScripts import PostUtils

# Processor identification
TOOLTIP = """
Generate G-code for Carbide 3D Shapeoko CNC machines using GRBL.
Compatible with Carbide Motion and other GRBL senders.
"""

TOOLTIP_ARGS = """
--precision=N: Coordinate precision (default: 4)
--metric: Output metric units (mm) - default
--imperial: Output imperial units (inches)
--safe-z=N: Safe Z height for moves (default: 10mm or 0.4in)
--spindle-wait=N: Spindle startup dwell time in seconds (default: 1.0)
--no-comments: Suppress operation comments
--no-line-numbers: Suppress line numbers
--bitsetter: BitSetter-friendly M6 (adds M0 for user confirmation)
--no-tool-change: Omit M6 commands (for machines without BitSetter)
--m6-as-pause: Replace M6 with an M0 pause (senders/GRBL that reject M6: UGS, CNCjs, generic)
--line-numbers: Prefix G-code lines with N numbers
--header="text|more": Extra comment lines at the top ('|' separates lines)
--bitrunner: BitRunner installed - M3 S starts the router, M5 stops it, G4 dwell for spin-up
--manual-router: no BitRunner - router-dial comments and M0 pauses to switch the router on/off
--bitsetter-installed: BitSetter installed - keep M6 T# so the sender measures each bit
--no-return-home: Don't move to X0 Y0 at the end
--blocks=B64: custom startup / footer / per-tool G-code (base64 JSON; written by Post Settings)
"""

# Default configuration
UNITS = "G21"  # Metric by default
UNIT_SPEED_FORMAT = "mm/min"
UNIT_FORMAT = "mm"
PRECISION = 4
SAFE_Z = 10.0  # Safe Z height in current units
SPINDLE_WAIT = 1.0  # Seconds to wait after spindle start
USE_COMMENTS = True
USE_LINE_NUMBERS = False
USE_BITSETTER = False  # BitSetter-friendly M6 with M0
OMIT_TOOL_CHANGE = False  # Omit M6 for machines without tool changer
M6_AS_PAUSE = False  # Emit M0 instead of M6 (UGS / CNCjs / plain GRBL)
HEADER_LINES = []  # Extra header comment lines
RETURN_HOME = True  # G0 X0 Y0 at the end
ROUTER_MODE = "legacy"  # "bitrunner" | "manual" | "legacy" (M3 S + dwell, no prompts)
BITSETTER_INSTALLED = False  # tool changes stay M6 T# for the sender's BitSetter cycle
ROTARY = None       # rotary.py settings while posting a rotary job
ROTARY_LETTER = "A"
CORNER_FEED = None  # {"min_pct", "angle", "distance", "radius"} when --corner-feed is given
LOAD_FEED = None    # {"min_pct", "max_pct", "nominal", "step"} when --load-feed is given
_LOAD = [None]      # the LoadFeed (height map) while posting a job
BLOCKS = {}  # {"startup": text, "footer": text, "tool_blocks": [{"match", "before", "after"}]}

# GRBL machine limits (Shapeoko typical)
RAPID_SPEED = 5000  # mm/min typical GRBL rapid speed

# Output formatting
now = datetime.datetime.now()


def parse_arguments(args):
    """
    Parse post-processor arguments.
    """
    global UNITS, UNIT_SPEED_FORMAT, UNIT_FORMAT, PRECISION
    global SAFE_Z, SPINDLE_WAIT, USE_COMMENTS, USE_LINE_NUMBERS
    global USE_BITSETTER, OMIT_TOOL_CHANGE, M6_AS_PAUSE, HEADER_LINES, RETURN_HOME
    global ROUTER_MODE, BITSETTER_INSTALLED, BLOCKS, CORNER_FEED, LOAD_FEED

    parser = argparse.ArgumentParser(prog="freeshapeoko_grbl", add_help=False)
    parser.add_argument("--precision", type=int, default=4)
    parser.add_argument("--metric", action="store_true", default=True)
    parser.add_argument("--imperial", action="store_true", default=False)
    parser.add_argument("--safe-z", type=float, default=None)
    parser.add_argument("--spindle-wait", type=float, default=1.0)
    parser.add_argument("--no-comments", action="store_true", default=False)
    parser.add_argument("--no-line-numbers", action="store_true", default=True)
    parser.add_argument("--bitsetter", action="store_true", default=False)
    parser.add_argument("--no-tool-change", action="store_true", default=False)
    parser.add_argument("--m6-as-pause", action="store_true", default=False)
    parser.add_argument("--line-numbers", action="store_true", default=False)
    parser.add_argument("--header", type=str, default="")
    parser.add_argument("--no-return-home", action="store_true", default=False)
    parser.add_argument("--bitrunner", action="store_true", default=False)
    parser.add_argument("--manual-router", action="store_true", default=False)
    parser.add_argument("--bitsetter-installed", action="store_true", default=False)
    parser.add_argument("--blocks", type=str, default="")
    parser.add_argument("--corner-feed", type=str, default="")
    parser.add_argument("--load-feed", type=str, default="")

    import shlex
    try:
        tokens = shlex.split(args)
    except ValueError:
        tokens = args.split()
    opts, _unknown = parser.parse_known_args(tokens)

    PRECISION = opts.precision

    if opts.imperial:
        UNITS = "G20"
        UNIT_SPEED_FORMAT = "in/min"
        UNIT_FORMAT = "in"
        # SAFE_Z is ALWAYS stored in mm (FreeCAD internal units)
        # If user specifies --safe-z with --imperial, it's in inches, convert to mm
        # Default is 10mm (will display as ~0.3937" in output)
        if opts.safe_z is not None:
            SAFE_Z = opts.safe_z * 25.4  # Convert user's inches to mm
        else:
            SAFE_Z = 10.0  # 10mm default (displays as 0.3937")
    else:
        UNITS = "G21"
        UNIT_SPEED_FORMAT = "mm/min"
        UNIT_FORMAT = "mm"
        # Metric: SAFE_Z in mm
        SAFE_Z = opts.safe_z if opts.safe_z is not None else 10.0

    SPINDLE_WAIT = opts.spindle_wait
    USE_COMMENTS = not opts.no_comments
    USE_LINE_NUMBERS = bool(opts.line_numbers)
    USE_BITSETTER = opts.bitsetter
    OMIT_TOOL_CHANGE = opts.no_tool_change
    M6_AS_PAUSE = opts.m6_as_pause
    HEADER_LINES = [h.strip() for h in opts.header.split("|") if h.strip()] if opts.header else []
    RETURN_HOME = not opts.no_return_home
    ROUTER_MODE = "bitrunner" if opts.bitrunner else ("manual" if opts.manual_router else "legacy")
    BITSETTER_INSTALLED = bool(opts.bitsetter_installed)
    BLOCKS = _decode_blocks(opts.blocks)
    CORNER_FEED = _decode_corner(opts.corner_feed)
    LOAD_FEED = _decode_load(opts.load_feed)


def _decode_corner(text):
    """--corner-feed=min_pct,angle,distance_mm,radius_mm -> settings dict, or None (off)."""
    if not text:
        return None
    try:
        v = [float(x) for x in text.split(",")]
        return {"enabled": True, "min_pct": v[0], "angle": v[1], "distance": v[2], "radius": v[3]}
    except (ValueError, IndexError):
        return None


def _decode_load(text):
    """--load-feed=min_pct,max_pct,nominal_pct,step_mm -> settings dict, or None (off)."""
    if not text:
        return None
    try:
        v = [float(x) for x in text.split(",")]
        return {"enabled": True, "min_pct": v[0], "max_pct": v[1], "nominal": v[2],
                "step": v[3] if len(v) > 3 else 2.0}
    except (ValueError, IndexError):
        print("freeshapeoko_grbl: ignoring bad --load-feed value {!r}".format(text))
        return None


def _load_commands(commands, pos, tc):
    """The op's commands with load-based feeds (unchanged when off / no stock)."""
    lf = _LOAD[0]
    if lf is None:
        return commands
    try:
        import simulation as _sim
        feed = getattr(tc, "HorizFeed", 0) if tc is not None else 0
        feed = float(getattr(feed, "Value", feed) or 0)
        out, _stats = lf.apply(commands, pos, _sim._bit_from_tc(tc), feed)
        return [Path.Command(c.Name, c.Parameters) for c in out]
    except Exception as e:
        print("freeshapeoko_grbl: load feed skipped ({})".format(e))
        return commands


def _corner_commands(commands, pos, tc):
    """The op's commands with the adaptive corner slow-down applied (unchanged when it is off)."""
    if not CORNER_FEED:
        return commands
    try:
        if _corner_feed is None:
            return commands
        feed = getattr(tc, "HorizFeed", 0) if tc is not None else 0
        feed = float(getattr(feed, "Value", feed) or 0)
        out, _stats = _corner_feed.apply(commands, pos, CORNER_FEED, feed)
        return [Path.Command(c.Name, c.Parameters) for c in out]
    except Exception as e:
        print("freeshapeoko_grbl: corner feed skipped ({})".format(e))
        return commands


def _decode_blocks(text):
    if not text:
        return {}
    import base64
    import json
    try:
        data = json.loads(base64.urlsafe_b64decode(text.encode("ascii")).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _job_label(objectslist):
    for o in objectslist:
        try:
            for d in o.Document.Objects:
                if hasattr(d, "Operations") and hasattr(d, "Stock"):
                    return d.Label
        except Exception:
            pass
    return ""


def _dressup_base(obj):
    """The single operation a dressup wraps (a Profile's Base is a list of (object, subs): not a dressup)."""
    base = getattr(obj, "Base", None)
    if base is None or base is obj or isinstance(base, (list, tuple)) or not hasattr(base, "Path"):
        return None
    # A real document object has a string Name. unittest.mock.Mock auto-creates Base, Path and
    # Name, which used to make the dressup walk below loop forever in the CI unit tests.
    if not isinstance(getattr(base, "Name", None), str):
        return None
    return base


def _tool_controller(obj):
    for _ in range(8):
        tc = getattr(obj, "ToolController", None)
        if tc:
            return tc
        obj = _dressup_base(obj)
        if obj is None:
            return None
    return None


def _job_material(objectslist):
    for o in objectslist:
        try:
            for d in o.Document.Objects:
                if hasattr(d, "Operations") and "FreeShapeokoMaterial" in d.PropertiesList:
                    return d.FreeShapeokoMaterial or ""
        except Exception:
            pass
    return ""


def _expand(text, ctx):
    """{placeholder} substitution; unknown names and stray braces stay as written."""
    import re
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx[m.group(1)]) if m.group(1) in ctx else m.group(0),
                  str(text or ""))


def _tool_type(tc):
    """Best-effort 'endmill' / 'vbit' / 'ballend' / ... from the tool bit's shape or the library entry."""
    tool = getattr(tc, "Tool", None)
    text = " ".join(str(getattr(tool, a, "") or "") for a in ("ShapeType", "Shape", "Label")) + " " + \
        str(getattr(tc, "Label", "") or "")
    t = text.lower().replace("-", "").replace(" ", "").replace("_", "")
    for key, name in (("vbit", "vbit"), ("ballnose", "ballend"), ("ballend", "ballend"), ("ball", "ballend"),
                      ("chamfer", "chamfer"), ("engrav", "vbit"), ("surfac", "surfacing"), ("flycutter", "surfacing"),
                      ("drill", "drill")):
        if key in t:
            return name
    return "endmill"


def _tool_ctx(base, tc, tool_number, event=None):
    """Context for tool blocks. event = (n, sequence): the n-th tool change of the job (1-based) and every
    tool-change's tool number in order, for first_tool / last_tool / prev_tool / tool_index."""
    ctx = dict(base)
    n, seq = event or (0, [])
    prev = 0
    if n > 1 and n - 2 < len(seq):
        try:
            prev = int(seq[n - 2] or 0)
        except Exception:
            prev = 0
    ctx.update({"tool_index": n, "first_tool": n <= 1, "last_tool": bool(seq) and n >= len(seq),
                "prev_tool": prev, "tool_changed": int(tool_number or 0) != prev,
                "tool_type": _tool_type(tc)})
    tool = getattr(tc, "Tool", None)
    dia = 0.0
    try:
        dia = float(tool.Diameter.Value if hasattr(tool.Diameter, "Value") else tool.Diameter)
    except Exception:
        pass
    ctx.update({"tool": tool_number, "tool_name": getattr(tc, "Label", "") or "",
                "tool_dia": format_coord(dia),
                "rpm": int(getattr(tc, "SpindleSpeed", 0) or 0),
                "feed": format_speed(_speed_mm(getattr(tc, "HorizFeed", 0))),
                "plunge": format_speed(_speed_mm(getattr(tc, "VertFeed", 0)))})
    return ctx


def _speed_mm(v):
    """Tool controller feed as the number the post prints after F (FreeShapeoko stores mm/min in it)."""
    try:
        return float(getattr(v, "Value", v))
    except Exception:
        return 0.0


def _render_block(text, ctx):
    """Conditionals + placeholders; a broken condition posts a comment instead of failing the job."""
    if post_template is None:
        if any(ln.lstrip().startswith("#") and ln.lstrip()[1:].lstrip().lower().startswith(("if", "elif", "else", "endif"))
               for ln in str(text or "").split("\n")):
            return "; Custom block skipped: conditional blocks need post_template.py next to the post"
        return _expand(text, ctx)
    out, err = post_template.safe_render(text, ctx)
    if err:
        return "; Custom block skipped: " + err.replace("\n", " ")
    return out


def _block_lines(text, ctx, label):
    lines = [ln for ln in _render_block(text, ctx).split("\n") if ln.strip()]
    if not lines:
        return []
    return ["; " + label] + lines


def _tool_block_lines(when, tc, tool_number, base, event=None):
    out = []
    name = getattr(tc, "Label", "") or ""
    for rule in BLOCKS.get("tool_blocks", []):
        text = rule.get(when, "")
        if not text:
            continue
        m = (rule.get("match") or "*").strip()
        parts = [p.strip() for p in m.split(",") if p.strip()]
        if m == "*":
            hit = True
        elif parts and all(p.isdigit() for p in parts):
            hit = str(tool_number) in [str(int(p)) for p in parts]
        else:
            hit = m.lower() in name.lower()
        if hit:
            out += _block_lines(text, _tool_ctx(base, tc, tool_number, event),
                                "Custom {} tool change T{}".format(when, tool_number))
    return out


def expand_canned_cycle(cmd_name, params, current_x, current_y, current_z, retract_mode="G98", r_plane=None):
    """
    Expand canned drilling cycles (G81/G82/G83) into G0/G1 moves for GRBL.
    
    GRBL does not support canned cycles, so we must expand them manually.
    
    Args:
        cmd_name: Canned cycle command (G81, G82, or G83)
        params: Command parameters dict (X, Y, Z, R, Q, P, etc.)
        current_x, current_y, current_z: Current tool position
        retract_mode: G98 (retract to R) or G99 (retract to initial Z)
        r_plane: R plane height (retract height) - defaults to current_z if not in params
    
    Returns:
        List of G-code lines to perform the drilling cycle
    """
    lines = []
    
    # Extract parameters
    x = params.get('X', current_x)
    y = params.get('Y', current_y)
    z_depth = params.get('Z', current_z)  # Final drill depth
    r = params.get('R', r_plane if r_plane is not None else current_z)  # R plane (retract height)
    q = params.get('Q', 0)  # Peck increment (G83 only)
    p = params.get('P', 0)  # Dwell time in seconds (G82 only)
    
    # Move to XY position at safe height (rapid)
    if x != current_x or y != current_y:
        lines.append(format_move("G0", {"X": x, "Y": y}))
    
    # Rapid down to R plane
    if current_z > r:
        lines.append(format_move("G0", {"Z": r}))
    
    # Get feed rate from params or use a default
    # F is typically set modally before the canned cycle
    feed_rate = params.get('F', 0)
    
    # Drilling based on cycle type
    if cmd_name in ["G81"]:
        # G81: Simple drill
        # Feed to depth with explicit feed rate
        if feed_rate > 0:
            lines.append(format_move("G1", {"Z": z_depth, "F": feed_rate}))
        else:
            lines.append(format_move("G1", {"Z": z_depth}))
        
        # Retract
        if retract_mode == "G98":
            lines.append(format_move("G0", {"Z": r}))
        else:  # G99
            lines.append(format_move("G0", {"Z": current_z}))
    
    elif cmd_name in ["G82"]:
        # G82: Drill with dwell
        # Feed to depth with explicit feed rate
        if feed_rate > 0:
            lines.append(format_move("G1", {"Z": z_depth, "F": feed_rate}))
        else:
            lines.append(format_move("G1", {"Z": z_depth}))
        
        # Dwell at bottom
        if p > 0:
            lines.append(f"G4 P{p:.2f}")
        
        # Retract
        if retract_mode == "G98":
            lines.append(format_move("G0", {"Z": r}))
        else:  # G99
            lines.append(format_move("G0", {"Z": current_z}))
    
    elif cmd_name in ["G83"]:
        # G83: Peck drilling
        if q <= 0:
            # No peck specified, treat as G81
            if feed_rate > 0:
                lines.append(format_move("G1", {"Z": z_depth, "F": feed_rate}))
            else:
                lines.append(format_move("G1", {"Z": z_depth}))
            if retract_mode == "G98":
                lines.append(format_move("G0", {"Z": r}))
            else:
                lines.append(format_move("G0", {"Z": current_z}))
        else:
            # Peck drilling with Q increment
            current_depth = r
            first_peck = True
            while current_depth > z_depth:
                # Calculate next peck depth
                next_depth = max(current_depth - q, z_depth)
                
                # Feed down - add F on first peck and after any G0
                if first_peck and feed_rate > 0:
                    lines.append(format_move("G1", {"Z": next_depth, "F": feed_rate}))
                    first_peck = False
                else:
                    lines.append(format_move("G1", {"Z": next_depth}))
                
                # Retract for chip clearing (unless we're at final depth)
                if next_depth > z_depth:
                    # Retract to R plane for chip clearing
                    lines.append(format_move("G0", {"Z": r}))
                    # Rapid back down to slightly above last depth
                    lines.append(format_move("G0", {"Z": next_depth + 0.5}))  # 0.5mm above last depth
                    # Next G1 needs F after a G0
                    if feed_rate > 0:
                        first_peck = True  # Set F on next peck
                
                current_depth = next_depth
            
            # Final retract
            if retract_mode == "G98":
                lines.append(format_move("G0", {"Z": r}))
            else:
                lines.append(format_move("G0", {"Z": current_z}))
    
    return lines


def _router_dial_comment(tc, rpm):
    """Dial hint like 'Set router dial to 3 ~ 18250 RPM' for the job's router, or None."""
    try:
        router_id = None
        for o in tc.Document.Objects:
            if "FreeShapeokoRouter" in o.PropertiesList:
                router_id = o.FreeShapeokoRouter
                break
        if not router_id:
            return None
        import feeds_speeds
        return feeds_speeds.dial_comment(router_id, float(rpm))
    except Exception:
        return None


def export(objectslist, filename, argstring):
    """Post *objectslist* (see _export). A rotary job lifts Safe Z by the radius while posting when Z0 is the
    rotation axis; the module state is restored afterwards."""
    global SAFE_Z, ROTARY, ROTARY_LETTER, UNITS, UNIT_FORMAT, UNIT_SPEED_FORMAT
    if argstring:
        parse_arguments(argstring)
    base_safe = SAFE_Z
    base_units = (UNITS, UNIT_FORMAT, UNIT_SPEED_FORMAT)
    try:
        rs = _rotary.get_job(_rotary.job_of(objectslist)) if _rotary is not None else None
        ROTARY = rs if rs and rs["enabled"] else None
        if ROTARY:
            ROTARY_LETTER = _rotary.letter(ROTARY)
            SAFE_Z = base_safe + _rotary.z_offset(ROTARY)
            # Rotary jobs always post in mm: under G20 controllers scale some axis words by 25.4 (a Y-port
            # rotary's degrees on stock GRBL, A on some 4-axis builds) and mix inch feeds with degrees.
            _IMPERIAL_REQUESTED[0] = UNITS == "G20"
            UNITS, UNIT_FORMAT, UNIT_SPEED_FORMAT = "G21", "mm", "mm/min"
        _LOAD[0] = None
        if LOAD_FEED and _load_feed is not None and _rotary is not None and not ROTARY:
            try:
                _LOAD[0] = _load_feed.for_job(_rotary.job_of(objectslist), LOAD_FEED)
            except Exception as e:
                print("freeshapeoko_grbl: load feed off ({})".format(e))
        return _export(objectslist, filename, None)
    finally:
        _LOAD[0] = None
        SAFE_Z = base_safe
        UNITS, UNIT_FORMAT, UNIT_SPEED_FORMAT = base_units
        _IMPERIAL_REQUESTED[0] = False
        ROTARY = None


_IMPERIAL_REQUESTED = [False]


def base_units_imperial():
    """True when the job asked for inches but a rotary post switched to mm."""
    return _IMPERIAL_REQUESTED[0]


def _export(objectslist, filename, argstring):
    """
    Main export function called by FreeCAD Path.

    Args:
        objectslist: List of Path objects to export
        filename: Output file path
        argstring: Post-processor arguments string
    """
    global PRECISION, UNITS, UNIT_FORMAT, UNIT_SPEED_FORMAT
    global SAFE_Z, SPINDLE_WAIT, USE_COMMENTS, USE_LINE_NUMBERS

    # Parse arguments
    if argstring:
        parse_arguments(argstring)

    # Initialize
    gcode = []
    current_tool = None
    current_tc = None  # Current tool controller
    spindle_on = False
    router_on = False  # manual router: an "ON" prompt has been issued
    tc_spindle_done = False  # the M6 handler already emitted the tool controller's M3 S
    pending_after = []  # custom "after tool change" lines, flushed once the M6 handling is done
    
    # Track current position for canned cycle expansion
    current_x = 0.0
    current_y = 0.0
    current_z = SAFE_Z
    retract_mode = "G98"  # G98 = retract to R, G99 = retract to initial Z
    r_plane = None  # R plane for canned cycles

    # Header
    gcode.append("; G-code generated by FreeShapeoko GRBL Post-Processor")
    gcode.append(f"; for Carbide 3D Shapeoko CNC machines")
    gcode.append(f"; Generated: {now.strftime('%Y-%m-%d %H:%M:%S')}")
    # Format version properly - App.Version() returns a tuple/list
    version = App.Version()
    version_str = '.'.join(str(v) for v in version[:3]) if isinstance(version, (list, tuple)) else str(version)
    gcode.append(f"; FreeCAD Version: {version_str}")
    gcode.append(";")
    gcode.append("; IMPORTANT: This G-code is intended for GRBL-based controllers")
    gcode.append("; such as Carbide Motion. Always verify safe operation")
    gcode.append("; before running on your machine.")
    gcode.append(";")
    if ROUTER_MODE != "legacy" or BITSETTER_INSTALLED:
        acc = []
        acc.append("BitSetter" if BITSETTER_INSTALLED else "no tool length sensor")
        acc.append("BitRunner (router switched by M3/M5)" if ROUTER_MODE == "bitrunner"
                   else ("manual router (pauses to switch it on/off)" if ROUTER_MODE == "manual"
                         else "router control unchanged"))
        gcode.append("; Accessories: " + ", ".join(acc))
        gcode.append(";")
    base_ctx = {"job": _job_label(objectslist), "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M"), "units": UNIT_FORMAT, "safe_z": format_coord(SAFE_Z),
                "tool_count": sum(1 for o in objectslist if hasattr(o, "Path")
                                  for c in o.Path.Commands if c.Name == "M6")}
    tool_sequence = [c.Parameters.get("T") for o in objectslist if hasattr(o, "Path")
                     for c in o.Path.Commands if c.Name == "M6"]
    tool_event_no = 0
    base_ctx.update({"metric": UNIT_FORMAT == "mm", "imperial": UNIT_FORMAT != "mm", "router": ROUTER_MODE,
                     "bitsetter": BITSETTER_INSTALLED, "material": _job_material(objectslist)})
    for h in HEADER_LINES:
        gcode.append("; " + _expand(h, base_ctx))
    if HEADER_LINES:
        gcode.append(";")

    # Safe start sequence
    gcode.append("; Begin setup")
    gcode.append("G90 ; Absolute positioning")
    gcode.append(f"{UNITS} ; Set units")
    gcode.append("G17 ; XY plane")
    if ROTARY:
        gcode.append("; " + _rotary.describe(ROTARY))
        if base_units_imperial():
            gcode.append("; Rotary jobs are posted in millimetres (G21) so angle words are never unit-converted")
    rot_pos = (0.0, 0.0, SAFE_Z - (_rotary.z_offset(ROTARY) if ROTARY else 0.0))   # flat-job position
    gcode.append("G94 ; Feed rate per minute")
    gcode.append("")

    for line in _block_lines(BLOCKS.get("startup", ""), base_ctx, "Startup sequence"):
        gcode.append(line)
    if BLOCKS.get("startup"):
        gcode.append("")

    # Move to safe Z before starting
    gcode.append("; Move to safe Z height")
    gcode.append(f"G0 Z{format_coord(SAFE_Z)}")
    gcode.append("")

    # An operation wrapped by a dressup (Tags, Dogbone ...) is cut by the dressup, never twice
    shadowed = set()
    for o in objectslist:
        b = _dressup_base(o)
        seen = set()
        while b is not None and id(b) not in seen:
            seen.add(id(b))
            name = getattr(b, "Name", None)
            if isinstance(name, str):
                shadowed.add(name)
            b = _dressup_base(b)

    # Process all path objects
    for obj in objectslist:
        if not hasattr(obj, "Path"):
            continue
        if obj.Name in shadowed:
            continue

        # Get tool controller for this operation (a dressup uses its base operation's)
        op_tc = _tool_controller(obj)
        if op_tc:
            current_tc = op_tc
        elif hasattr(obj, "SpindleSpeed") and hasattr(obj, "ToolNumber"):
            # a tool controller in the job list: its own M6 must use its own speed
            current_tc = obj

        if USE_COMMENTS:
            gcode.append(f"; Operation: {obj.Label}")

        op_cmds = _corner_commands(obj.Path.Commands, (current_x, current_y, current_z), current_tc)
        op_cmds = _load_commands(op_cmds, (current_x, current_y, current_z), current_tc)
        if ROTARY:
            hf = getattr(current_tc, "HorizFeed", 0) if current_tc is not None else 0
            op_cmds, rot_pos = _rotary.wrap_commands(op_cmds, rot_pos, ROTARY,
                                                     float(getattr(hf, "Value", hf) or 0) or 1000.0)
            op_cmds = [Path.Command(c.Name, c.Parameters) for c in op_cmds]
        for command in op_cmds:
            # Handle canned cycles specially - expand them
            if command.Name in ["G81", "G82", "G83"]:
                # Note: do NOT echo the canned cycle name in comments
                # Tests check raw G-code text for G81/G82/G83
                expanded = expand_canned_cycle(
                    command.Name, 
                    command.Parameters, 
                    current_x, 
                    current_y, 
                    current_z,
                    retract_mode,
                    r_plane
                )
                for line in expanded:
                    gcode.append(line)
                
                # Update position after cycle
                if 'X' in command.Parameters:
                    current_x = command.Parameters['X']
                if 'Y' in command.Parameters:
                    current_y = command.Parameters['Y']
                # After cycle, we're at R plane or initial Z
                if 'R' in command.Parameters:
                    r_plane = command.Parameters['R']
                    if retract_mode == "G98":
                        current_z = r_plane
                
                continue  # Skip normal processing
            
            # Track retract mode for canned cycles
            if command.Name == "G98":
                retract_mode = "G98"
                continue
            elif command.Name == "G99":
                retract_mode = "G99"
                continue
            
            # Track R plane for canned cycles
            if 'R' in command.Parameters and command.Name.startswith('G'):
                r_plane = command.Parameters['R']
            
            if command.Name in ("M3", "M4") and tc_spindle_done:
                tc_spindle_done = False  # the TC's own M3 S, already emitted at its M6
                spindle_on = True
                continue
            if command.Name not in ("M6",) and not command.Name.startswith("("):
                tc_spindle_done = False
            cmd_string = process_command(command, current_tool, spindle_on, current_tc)
            
            # Update position tracking
            if command.Name in ["G0", "G1", "G00", "G01"]:
                if 'X' in command.Parameters:
                    current_x = command.Parameters['X']
                if 'Y' in command.Parameters:
                    current_y = command.Parameters['Y']
                if 'Z' in command.Parameters:
                    current_z = command.Parameters['Z']

            if cmd_string:
                # Track tool changes
                if command.Name == "M6":
                    current_tool = command.Parameters.get("T", current_tool)
                    tool_event_no += 1
                    event = (tool_event_no, tool_sequence)
                    gcode.extend(_tool_block_lines("before", current_tc, int(current_tool or 0), base_ctx, event))
                    pending_after = _tool_block_lines("after", current_tc, int(current_tool or 0), base_ctx, event)
                    
                    # Handle tool change based on flags
                    if OMIT_TOOL_CHANGE:
                        # Skip M6 entirely for machines without tool changer
                        cmd_string = None
                    elif current_tc:
                        spindle_speed = getattr(current_tc, "SpindleSpeed", 0)
                        if spindle_speed > 0:
                            if ROUTER_MODE == "manual" and router_on and not M6_AS_PAUSE:
                                # M6 senders show their own tool prompt; the router is the user's job
                                idx = cmd_string.rfind("M6 T")
                                cmd_string = (cmd_string[:idx] + "M0 ; Turn the router OFF for the "
                                              "tool change, then resume\n" + cmd_string[idx:])
                            elif ROUTER_MODE == "manual" and router_on and M6_AS_PAUSE:
                                cmd_string = cmd_string.replace(", then resume",
                                                                ", switch the router OFF first, then resume")
                            if BITSETTER_INSTALLED and USE_COMMENTS:
                                if M6_AS_PAUSE:
                                    cmd_string += ("\n; BitSetter: this sender has no M6 cycle - "
                                                   "measure the new bit and re-zero Z before resuming")
                                else:
                                    cmd_string += "\n; BitSetter: the sender measures this bit at M6"
                            gcode.append(cmd_string)
                            # Add M0 for BitSetter workflow
                            if USE_BITSETTER:
                                gcode.append("M0 ; Pause for BitSetter tool length measurement")
                            # Emit M3 S after tool change with ToolController spindle speed
                            gcode.append(f"M3 S{int(spindle_speed)}")
                            dial_text = _router_dial_comment(current_tc, spindle_speed)
                            if USE_COMMENTS and dial_text:
                                gcode.append(f"({dial_text})")
                            if ROUTER_MODE == "manual":
                                hint = dial_text or f"{int(spindle_speed)} RPM"
                                gcode.append(f"M0 ; Turn the router ON ({hint}), then resume")
                                router_on = True
                            elif SPINDLE_WAIT > 0:
                                gcode.append(f"G4 P{SPINDLE_WAIT} ; Spindle startup dwell")
                            spindle_on = True
                            tc_spindle_done = True
                            cmd_string = None  # Already appended
                        elif obj is current_tc:
                            # tool controller without a speed (old files): plain tool change,
                            # as before; the router has to be started by hand
                            if ROUTER_MODE == "manual":
                                cmd_string += "\nM0 ; Turn the router ON, then resume"
                                router_on = True
                        else:
                            raise ValueError(f"Tool controller '{current_tc.Label}' has zero spindle speed. Set SpindleSpeed before posting.")

                # Track spindle state
                if command.Name in ["M3", "M4"]:
                    spindle_on = True
                elif command.Name == "M5":
                    spindle_on = False

                if cmd_string:
                    gcode.append(cmd_string)
                if pending_after:
                    gcode.extend(pending_after)
                    pending_after = []

    # Safe end sequence
    gcode.append("")
    gcode.append("; End of program")
    gcode.append("M5 ; Spindle off")
    gcode.append(f"G0 Z{format_coord(SAFE_Z)} ; Retract to safe Z")
    if ROUTER_MODE == "manual" and router_on:
        gcode.append("M0 ; Job done - turn the router OFF, then resume")
    if RETURN_HOME:
        if ROTARY:
            gcode.append("G0 {}0 {}0 ; Return to origin".format(_rotary.linear_axis(ROTARY), ROTARY_LETTER))
        else:
            gcode.append("G0 X0 Y0 ; Return to origin")
    gcode.extend(_block_lines(BLOCKS.get("footer", ""), base_ctx, "Footer"))
    gcode.append("M2 ; Program end")
    gcode.append("")

    gcode_str = "\n".join(finish_lines("\n".join(gcode).split("\n")))

    # FreeCAD 1.x WrapperPost passes "-" and expects the G-code string back;
    # older callers pass a real path and expect the file to be written.
    if filename and filename != "-":
        with open(filename, "w", encoding="utf-8") as f:
            f.write(gcode_str)

    return gcode_str


def finish_lines(lines):
    """Apply --no-comments (strip ';' and '( )' comments, drop empty lines) and --line-numbers
    (N10, N20, ... on every line that carries a command)."""
    import re
    out = []
    n = 0
    for line in lines:
        if not USE_COMMENTS:
            line = re.sub(r"\([^)]*\)", "", line)
            line = line.split(";", 1)[0].rstrip()
            if not line.strip():
                continue
        code = re.sub(r"\([^)]*\)", "", line).split(";", 1)[0].strip()
        if USE_LINE_NUMBERS and code:
            n += 10
            line = f"N{n} {line}"
        out.append(line)
    return out


def process_command(command, current_tool, spindle_on, current_tc=None):
    """
    Process a single Path command and return G-code string.

    Args:
        command: FreeCAD Path command
        current_tool: Current tool number
        spindle_on: Whether spindle is currently on
        current_tc: Current tool controller (for feeds/speeds)

    Returns:
        G-code string or None
    """
    cmd = command.Name
    params = command.Parameters

    # Handle different command types
    if cmd in ["G0", "G1", "G2", "G3"]:
        # Linear/circular moves
        # For feed moves without F parameter, add from tool controller
        if cmd in ["G1", "G2", "G3"] and "F" not in params and current_tc:
            # Use HorizFeed for horizontal moves, VertFeed for plunge moves
            # For now, default to HorizFeed (most common)
            feed_rate = getattr(current_tc, "HorizFeed", 0)
            if "Z" in params and params.get("Z", 0) < 0 and "X" not in params and "Y" not in params:
                # Pure plunge move - use VertFeed if available
                feed_rate = getattr(current_tc, "VertFeed", feed_rate)
            feed_rate = float(getattr(feed_rate, "Value", feed_rate))  # Quantity -> float (same units as op F)
            
            if feed_rate > 0:
                params = dict(params)  # Make a copy
                params["F"] = feed_rate
            else:
                raise ValueError(f"Tool controller '{current_tc.Label}' has zero feed rate. Set HorizFeed and VertFeed before posting.")
        
        return format_move(cmd, params)

    elif cmd == "M6":
        # Tool change - GRBL-safe version
        return format_tool_change(params)

    elif cmd in ["M3", "M4"]:
        # Spindle on (M3=CW, M4=CCW)
        return format_spindle_on(cmd, params)

    elif cmd == "M5":
        # Spindle off
        return "M5"

    elif cmd in ["G80", "G81", "G82", "G83"]:
        # Canned cycles - handled in main export loop via expand_canned_cycle()
        # Should not reach here
        if USE_COMMENTS:
            return f"; Error: Canned cycle {cmd} not expanded - check post-processor"
        return None

    elif cmd in ["G43", "G44", "G49"]:
        # Tool length compensation - GRBL doesn't support
        if USE_COMMENTS:
            return f"; Skipping unsupported command: {cmd}"
        return None

    elif cmd in ["G40", "G41", "G42"]:
        # Cutter compensation - typically not used
        if USE_COMMENTS:
            return f"; Cutter compensation {cmd}"
        return cmd

    else:
        # Pass through other commands as-is
        return format_generic_command(cmd, params)


def format_move(cmd, params):
    """
    Format a movement command (G0, G1, G2, G3).
    """
    parts = [cmd]

    # Position coordinates
    for axis in ["X", "Y", "Z"]:
        if axis in params:
            parts.append(f"{axis}{format_coord(params[axis])}")

    if "A" in params:                  # rotary angle (degrees, never unit-converted)
        parts.append("{}{:.{}f}".format(ROTARY_LETTER, float(params["A"]), max(PRECISION, 3)))

    # Arc parameters
    for param in ["I", "J", "K"]:
        if param in params:
            parts.append(f"{param}{format_coord(params[param])}")

    # Feed rate for G1/G2/G3
    if cmd in ["G1", "G2", "G3"] and "F" in params:
        parts.append(f"F{format_speed(params['F'])}")

    return " ".join(parts)


def format_tool_change(params):
    """
    Format a tool change command for GRBL/Carbide Motion.

    Carbide Motion expects:
    1. Retract to safe Z
    2. M5 to stop spindle
    3. M6 (optional, some configs ignore it)
    4. User manually changes tool
    5. M3/M4 to restart spindle after tool change
    """
    tool_num = int(params.get("T", 0))

    lines = []
    if USE_COMMENTS:
        lines.append(f"; Tool change to T{tool_num}")
    lines.append("M5 ; Stop spindle for tool change")
    lines.append(f"G0 Z{format_coord(SAFE_Z)} ; Retract to safe Z")

    if USE_COMMENTS:
        lines.append(f"; Manually change to tool T{tool_num} and resume")

    if M6_AS_PAUSE:
        # GRBL 1.1 rejects M6 (error:20) unless the sender intercepts it: pause instead
        lines.append(f"M0 ; Change to tool T{tool_num}, then resume")
        return "\n".join(lines)

    # M6 Tx - Carbide Motion will pause here for manual tool change
    # Format T as integer (not T1.0)
    lines.append(f"M6 T{tool_num}")

    return "\n".join(lines)


def format_spindle_on(cmd, params):
    """
    Format spindle on command with optional speed and dwell.
    """
    lines = [cmd]  # M3 or M4

    # Add spindle speed if specified
    if "S" in params:
        lines[0] += f" S{int(params['S'])}"

    # Add dwell for spindle startup
    if SPINDLE_WAIT > 0:
        lines.append(f"G4 P{SPINDLE_WAIT} ; Spindle startup dwell")

    return "\n".join(lines)


def format_generic_command(cmd, params):
    """
    Format a generic command with parameters.
    """
    parts = [cmd]
    for key, value in params.items():
        if isinstance(value, (int, float)):
            if key in ["X", "Y", "Z", "I", "J", "K", "R"]:
                parts.append(f"{key}{format_coord(value)}")
            elif key == "F":
                parts.append(f"{key}{format_speed(value)}")
            else:
                parts.append(f"{key}{value}")
    return " ".join(parts)


def format_coord(value):
    """
    Format a coordinate value with proper precision.
    Converts to inches if UNITS is G20 (imperial).
    """
    if UNITS == "G20":
        # Convert mm to inches
        value = value / 25.4
    return f"{value:.{PRECISION}f}".rstrip("0").rstrip(".")


def format_speed(value):
    """
    Format a feed rate value.
    Converts to in/min if UNITS is G20 (imperial).
    """
    if UNITS == "G20":
        # Convert mm/min to in/min
        value = value / 25.4
    return f"{value:.1f}".rstrip("0").rstrip(".")


# FreeCAD Path post-processor interface
# These are queried by FreeCAD's Path workbench
def tooltip():
    """Return tooltip string."""
    return TOOLTIP


def tooltipArgs():
    """Return tooltip for arguments."""
    return TOOLTIP_ARGS


if __name__ == "__main__":
    print("FreeShapeoko GRBL Post-Processor for FreeCAD Path")
    print("This script should be used within FreeCAD Path workbench")
    print(tooltip())
    print(tooltipArgs())
