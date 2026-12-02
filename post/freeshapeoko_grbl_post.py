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
    global USE_BITSETTER, OMIT_TOOL_CHANGE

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

    opts = parser.parse_args(args.split())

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
    USE_LINE_NUMBERS = not opts.no_line_numbers
    USE_BITSETTER = opts.bitsetter
    OMIT_TOOL_CHANGE = opts.no_tool_change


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

    # Safe start sequence
    gcode.append("; Begin setup")
    gcode.append("G90 ; Absolute positioning")
    gcode.append(f"{UNITS} ; Set units")
    gcode.append("G17 ; XY plane")
    gcode.append("G94 ; Feed rate per minute")
    gcode.append("")

    # Move to safe Z before starting
    gcode.append("; Move to safe Z height")
    gcode.append(f"G0 Z{format_coord(SAFE_Z)}")
    gcode.append("")

    # Process all path objects
    for obj in objectslist:
        if not hasattr(obj, "Path"):
            continue

        # Get tool controller for this operation
        op_tc = None
        if hasattr(obj, "ToolController") and obj.ToolController:
            op_tc = obj.ToolController
            current_tc = op_tc

        if USE_COMMENTS:
            gcode.append(f"; Operation: {obj.Label}")

        for command in obj.Path.Commands:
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
                    
                    # Handle tool change based on flags
                    if OMIT_TOOL_CHANGE:
                        # Skip M6 entirely for machines without tool changer
                        cmd_string = None
                    elif current_tc:
                        spindle_speed = getattr(current_tc, "SpindleSpeed", 0)
                        if spindle_speed > 0:
                            gcode.append(cmd_string)
                            # Add M0 for BitSetter workflow
                            if USE_BITSETTER:
                                gcode.append("M0 ; Pause for BitSetter tool length measurement")
                            # Emit M3 S after tool change with ToolController spindle speed
                            gcode.append(f"M3 S{int(spindle_speed)}")
                            if USE_COMMENTS:
                                dial_text = _router_dial_comment(current_tc, spindle_speed)
                                if dial_text:
                                    gcode.append(f"({dial_text})")
                            if SPINDLE_WAIT > 0:
                                gcode.append(f"G4 P{SPINDLE_WAIT} ; Spindle startup dwell")
                            spindle_on = True
                            cmd_string = None  # Already appended
                        else:
                            raise ValueError(f"Tool controller '{current_tc.Label}' has zero spindle speed. Set SpindleSpeed before posting.")

                # Track spindle state
                if command.Name in ["M3", "M4"]:
                    spindle_on = True
                elif command.Name == "M5":
                    spindle_on = False

                if cmd_string:
                    gcode.append(cmd_string)

    # Safe end sequence
    gcode.append("")
    gcode.append("; End of program")
    gcode.append("M5 ; Spindle off")
    gcode.append(f"G0 Z{format_coord(SAFE_Z)} ; Retract to safe Z")
    gcode.append("G0 X0 Y0 ; Return to origin (optional, comment out if not desired)")
    gcode.append("M2 ; Program end")
    gcode.append("")

    gcode_str = "\n".join(gcode)

    # FreeCAD 1.x WrapperPost passes "-" and expects the G-code string back;
    # older callers pass a real path and expect the file to be written.
    if filename and filename != "-":
        with open(filename, "w") as f:
            f.write(gcode_str)

    return gcode_str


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
