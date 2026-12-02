"""
Post and Save G-code Command

Runs the FreeShapeoko GRBL post-processor with preflight checks,
validates toolpaths against machine bounds, and saves G-code.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import re
import tempfile
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore

import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from machine_profiles import get_profile_manager
from units_manager import get_units_manager


class PostGcodeCommand:
    """
    Command to post-process and save G-code with preflight checks.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "PostGcode.svg")
        return {
            "Pixmap": icon_path,
            "MenuText": "Post and Save G-code...",
            "ToolTip": "Generate and save G-code with preflight checks",
        }

    def Activated(self):
        """Called when the command is executed."""
        # Find job
        job = self._find_job()
        if not job:
            QtGui.QMessageBox.warning(
                None,
                "No Job",
                "Please create a Path Job first (New Shapeoko Project or New Shapeoko Job)."
            )
            return

        # Apply the saved Post Settings (sender preset, formatting) to the job
        try:
            import sys
            import freeshapeoko_path
            if freeshapeoko_path.mod_path() not in sys.path:
                sys.path.insert(0, freeshapeoko_path.mod_path())
            import post_settings
            self._post_settings = post_settings.load()
            post_settings.apply_to_job(job, self._post_settings)
        except Exception as e:
            self._post_settings = None
            App.Console.PrintLog(f"FreeShapeoko: post settings not applied: {e}\n")

        # Run preflight checks
        warnings = self._preflight_check(job)
        
        if warnings:
            # Show warnings
            msg = "Preflight check found the following issues:\n\n"
            msg += "\n".join(f"• {w}" for w in warnings)
            msg += "\n\nDo you want to continue?"
            
            reply = QtGui.QMessageBox.question(
                None,
                "Preflight Warnings",
                msg,
                QtGui.QMessageBox.Yes | QtGui.QMessageBox.No,
                QtGui.QMessageBox.No
            )
            
            if reply != QtGui.QMessageBox.Yes:
                return

        # Show save dialog
        output_file = self._get_output_file(job)
        if not output_file:
            return

        # Post-process to temporary file first
        temp_file = tempfile.NamedTemporaryFile(mode='w', suffix='.nc', delete=False)
        temp_file.close()
        
        success = self._post_process(job, temp_file.name)
        
        if not success:
            try:
                os.unlink(temp_file.name)
            except:
                pass
            return
        
        # Show G-code review panel
        try:
            with open(temp_file.name, 'r') as f:
                gcode_content = f.read()
            
            dialog = GcodeReviewDialog(job, gcode_content, output_file)
            if dialog.exec_():
                # User clicked Save - copy temp file to final location
                import shutil
                shutil.copy2(temp_file.name, output_file)
                
                try:
                    from machine import settings as _msettings
                    _msettings.set_last_file(output_file)
                except Exception:
                    pass
                box = QtGui.QMessageBox()
                box.setWindowTitle("G-code Saved")
                box.setText(
                    f"G-code successfully saved to:\n{output_file}\n\n"
                    f"File size: {os.path.getsize(output_file)} bytes"
                )
                send_btn = box.addButton("Send to Machine", QtGui.QMessageBox.ActionRole)
                box.addButton(QtGui.QMessageBox.Ok)
                box.exec_()
                if box.clickedButton() is send_btn:
                    import commands.machine_panel as _mp
                    _mp.open_panel(load_file=output_file)
        finally:
            # Clean up temp file
            try:
                os.unlink(temp_file.name)
            except:
                pass

    def IsActive(self):
        """Return True if there's an active document with a job."""
        return self._find_job() is not None

    def _find_job(self):
        """Find the active Path Job in the document."""
        doc = App.ActiveDocument
        if not doc:
            return None

        for obj in doc.Objects:
            if hasattr(obj, "Proxy"):
                # Check if it's a job by looking for typical job properties
                if hasattr(obj, "Stock") and hasattr(obj, "Operations"):
                    return obj
        return None

    def _collision_warnings(self, job):
        """Messages from collisions.job_issues (errors first); empty when the checks are off or fail."""
        try:
            import sys
            import freeshapeoko_path
            if freeshapeoko_path.mod_path() not in sys.path:
                sys.path.insert(0, freeshapeoko_path.mod_path())
            import collisions
            issues = collisions.job_issues(job)
            issues.sort(key=lambda i: i.severity != collisions.ERROR)
            return ["{}: {}".format("Collision" if i.severity == collisions.ERROR else "Check", i.message())
                    for i in issues]
        except Exception as e:
            App.Console.PrintLog("FreeShapeoko: collision check skipped: {}\n".format(e))
            return []

    def _preflight_check(self, job):
        """
        Run preflight checks on the job.
        
        Returns:
            list of warning strings
        """
        warnings = []

        try:
            # Check if job has operations
            if not hasattr(job, "Operations") or len(job.Operations.Group) == 0:
                warnings.append("No operations in job")
                return warnings

            # Check stock bounds against machine profile
            profile_manager = get_profile_manager()
            profile = profile_manager.get_active_profile()
            
            if profile and hasattr(job, "Stock") and job.Stock:
                stock = job.Stock
                
                # Get stock dimensions
                if hasattr(stock, "Length"):
                    stock_x = stock.Length.Value
                    stock_y = stock.Width.Value
                    stock_z = stock.Height.Value
                elif hasattr(stock, "Shape"):
                    bbox = stock.Shape.BoundBox
                    stock_x = bbox.XLength
                    stock_y = bbox.YLength
                    stock_z = bbox.ZLength
                else:
                    stock_x = stock_y = stock_z = 0

                # Check bounds
                in_bounds, bound_warnings = profile.check_bounds(stock_x, stock_y, stock_z)
                if not in_bounds:
                    warnings.extend(bound_warnings)

            # Check for empty operations
            empty_ops = []
            for op in job.Operations.Group:
                if hasattr(op, "Path"):
                    if not op.Path or len(op.Path.Commands) == 0:
                        empty_ops.append(op.Label)

            if empty_ops:
                warnings.append(f"Empty toolpaths: {', '.join(empty_ops)}")

            # Check for missing tool controllers
            for op in job.Operations.Group:
                if hasattr(op, "ToolController"):
                    if not op.ToolController or not hasattr(op.ToolController, "Tool"):
                        warnings.append(f"Operation '{op.Label}' has no tool assigned")

            # Collision / gouge checks (Simulate's checks: rapids through stock, flute depth, shank, bottom)
            warnings.extend(self._collision_warnings(job))

            # Feeds and speeds: chipload and plunge rate against the table's recommendation
            try:
                import feed_check
                warnings.extend("Feeds: " + w for w in feed_check.job_feed_warnings(job))
            except Exception as e:
                App.Console.PrintLog("FreeShapeoko: feed check skipped: {}\n".format(e))

            # Tool wear: bits near or past the life you set in Tool Wear
            try:
                import tool_wear
                names = [str(tc.Label) for tc in job.Tools.Group]
                warnings.extend("Tool wear: " + w for w in tool_wear.warnings(names=names))
            except Exception as e:
                App.Console.PrintLog("FreeShapeoko: tool wear check skipped: {}\n".format(e))

        except Exception as e:
            App.Console.PrintError(f"Error during preflight check: {str(e)}\n")
            warnings.append(f"Preflight check error: {str(e)}")

        return warnings

    def _get_output_file(self, job):
        """
        Show save dialog and return selected file path.
        
        Returns:
            file path string or None if cancelled
        """
        doc = App.ActiveDocument
        
        # Get default filename from job or document
        if hasattr(job, "PostProcessorOutputFile") and job.PostProcessorOutputFile:
            default_file = job.PostProcessorOutputFile
        else:
            default_file = os.path.join(
                os.path.expanduser("~"),
                f"{doc.Name}.nc"
            )

        ext = (getattr(self, "_post_settings", None) or {}).get("extension", ".nc")
        root, old_ext = os.path.splitext(default_file)
        if old_ext.lower() in (".nc", ".gcode", ".tap", ""):
            default_file = root + ext
        filepath, _ = QtGui.QFileDialog.getSaveFileName(
            None,
            "Save G-code",
            default_file,
            f"G-code (*{ext});;G-code Files (*.nc *.gcode *.tap);;All Files (*.*)"
        )

        return filepath if filepath else None

    def _post_process(self, job, output_file):
        """
        Post-process the job and save to file.
        
        Returns:
            True if successful, False otherwise
        """
        try:
            # Set output file on job
            job.PostProcessorOutputFile = output_file

            # Ensure post-processor is set
            if not hasattr(job, "PostProcessor") or not job.PostProcessor:
                job.PostProcessor = "freeshapeoko_grbl"
                App.Console.PrintMessage("Set post-processor to freeshapeoko_grbl\n")

            # Import and run post-processor using FreeCAD 1.1 API
            try:
                # FreeCAD 1.x - use PostProcessorFactory
                from Path.Post.Processor import PostProcessorFactory
                
                App.Console.PrintMessage(f"Post-processing job '{job.Label}'...\n")
                App.Console.PrintMessage(f"Output file: {output_file}\n")
                
                # Get the post-processor instance
                post_processor = PostProcessorFactory.get_post_processor(
                    job,
                    job.PostProcessor
                )
                
                if not post_processor:
                    raise RuntimeError(f"Could not load post-processor: {job.PostProcessor}")
                
                # Export - returns list of (subpart, gcode) tuples
                # Caller must write files (see Path/Post/Command.py line 215)
                post_data = post_processor.export()
                
                # Write G-code to file
                with open(output_file, 'w', encoding='utf-8') as f:
                    for subpart, gcode in post_data:
                        f.write(gcode)
                
            except (ImportError, AttributeError) as e:
                # FreeCAD 0.21 fallback
                App.Console.PrintWarning(
                    f"Could not use Path.Post.Processor API ({e}), trying legacy method\n"
                )
                import PathScripts.PathPost as PathPost
                
                # Legacy API - best effort
                if hasattr(PathPost, 'export'):
                    gcode = PathPost.export([job], output_file, job.PostProcessorArgs)
                else:
                    raise RuntimeError("Could not find compatible post-processor API")
            
            # Verify file was created
            if not os.path.exists(output_file):
                raise RuntimeError("Post-processor did not create output file")

            App.Console.PrintMessage(f"✓ G-code saved: {output_file}\n")
            try:
                import workflow
                workflow.mark_posted(job, output_file)
            except Exception as e:
                App.Console.PrintLog(f"FreeShapeoko: could not record the post: {e}\n")
            return True

        except Exception as e:
            App.Console.PrintError(f"Error post-processing: {str(e)}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())
            QtGui.QMessageBox.critical(
                None,
                "Post-processing Error",
                f"Could not generate G-code:\n{str(e)}",
            )
            return False


class GcodeReviewDialog(QtGui.QDialog):
    """
    Dialog showing G-code review information before saving.
    """

    def __init__(self, job, gcode_content, output_file, parent=None):
        super(GcodeReviewDialog, self).__init__(parent)
        self.setWindowTitle("G-code Review")
        self.job = job
        self.gcode_content = gcode_content
        self.output_file = output_file
        self.units_manager = get_units_manager()
        self.setup_ui()

    def setup_ui(self):
        """Set up the dialog UI."""
        layout = QtGui.QVBoxLayout()
        layout.setSpacing(15)

        # Header
        header = QtGui.QLabel("<h2>G-code Review</h2>")
        header.setStyleSheet("QLabel { color: #2c5aa0; font-weight: bold; }")
        layout.addWidget(header)

        # File info
        file_info = QtGui.QLabel(f"<b>Output file:</b> {self.output_file}")
        file_info.setWordWrap(True)
        layout.addWidget(file_info)

        # Parse G-code
        stats = self._parse_gcode()

        # Statistics group
        stats_group = QtGui.QGroupBox("G-code Statistics")
        stats_layout = QtGui.QFormLayout()

        stats_layout.addRow("Line count:", QtGui.QLabel(f"{stats['line_count']:,}"))
        stats_layout.addRow("File size:", QtGui.QLabel(f"{stats['file_size']:,} bytes"))

        stats_group.setLayout(stats_layout)
        layout.addWidget(stats_group)

        # Bounds group
        bounds_group = QtGui.QGroupBox("Coordinate Bounds")
        bounds_layout = QtGui.QVBoxLayout()

        unit_label = self.units_manager.get_unit_label().strip()
        bounds_text = f"<b>X:</b> {stats['x_min']:.3f} to {stats['x_max']:.3f}{unit_label}<br>"
        bounds_text += f"<b>Y:</b> {stats['y_min']:.3f} to {stats['y_max']:.3f}{unit_label}<br>"
        bounds_text += f"<b>Z:</b> {stats['z_min']:.3f} to {stats['z_max']:.3f}{unit_label}"

        bounds_label = QtGui.QLabel(bounds_text)
        bounds_layout.addWidget(bounds_label)

        # Check bounds against machine profile
        profile_manager = get_profile_manager()
        profile = profile_manager.get_active_profile()

        if profile:
            x_range = stats['x_max'] - stats['x_min']
            y_range = stats['y_max'] - stats['y_min']
            z_range = stats['z_max'] - stats['z_min']

            # Convert to mm for comparison
            if stats['is_imperial']:
                x_range_mm = x_range * 25.4
                y_range_mm = y_range * 25.4
                z_range_mm = abs(z_range) * 25.4
            else:
                x_range_mm = x_range
                y_range_mm = y_range
                z_range_mm = abs(z_range)

            in_bounds, warnings = profile.check_bounds(x_range_mm, y_range_mm, z_range_mm)

            if not in_bounds:
                warning_text = "<b style='color: #d9534f;'>⚠ Warning: Exceeds machine capacity!</b><br>"
                warning_text += "<br>".join(warnings)
                warning_label = QtGui.QLabel(warning_text)
                warning_label.setWordWrap(True)
                warning_label.setStyleSheet("QLabel { background-color: #fff3cd; padding: 10px; border: 1px solid #ffc107; border-radius: 3px; }")
                bounds_layout.addWidget(warning_label)
            else:
                ok_label = QtGui.QLabel("✓ Within machine capacity")
                ok_label.setStyleSheet("QLabel { color: #5cb85c; }")
                bounds_layout.addWidget(ok_label)

        bounds_group.setLayout(bounds_layout)
        layout.addWidget(bounds_group)

        # Tools group
        if stats['tools']:
            tools_group = QtGui.QGroupBox("Tools Used")
            tools_layout = QtGui.QVBoxLayout()

            tools_text = ", ".join(f"T{t}" for t in sorted(stats['tools']))
            tools_label = QtGui.QLabel(f"<b>Tool numbers:</b> {tools_text}")
            tools_layout.addWidget(tools_label)

            tools_group.setLayout(tools_layout)
            layout.addWidget(tools_group)

        # Time estimate group
        time_group = QtGui.QGroupBox("Estimated Run Time")
        time_layout = QtGui.QVBoxLayout()

        minutes = int(stats['estimated_time_min'])
        seconds = int((stats['estimated_time_min'] - minutes) * 60)
        time_text = f"<b>{minutes}:{seconds:02d}</b> (minutes:seconds)"

        if stats['estimated_time_min'] > 0:
            time_text += "<br><i>Based on feed rates and move distances</i>"
        else:
            time_text = "<i>Could not estimate (no movement commands found)</i>"

        time_label = QtGui.QLabel(time_text)
        time_layout.addWidget(time_label)

        time_group.setLayout(time_layout)
        layout.addWidget(time_group)

        # Note
        note = QtGui.QLabel(
            "<i>Review the information above before saving. "
            "Click Save to write the G-code file, or Cancel to abort.</i>"
        )
        note.setWordWrap(True)
        note.setStyleSheet("QLabel { color: #666; font-size: 10px; }")
        layout.addWidget(note)

        # Buttons
        button_box = QtGui.QDialogButtonBox(
            QtGui.QDialogButtonBox.Save | QtGui.QDialogButtonBox.Cancel
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

        self.setLayout(layout)
        self.resize(500, 600)

    def _parse_gcode(self):
        """
        Parse G-code and extract statistics.
        
        Returns:
            dict with line_count, bounds, tools, estimated_time, etc.
        """
        stats = {
            'line_count': 0,
            'file_size': len(self.gcode_content),
            'x_min': float('inf'),
            'x_max': float('-inf'),
            'y_min': float('inf'),
            'y_max': float('-inf'),
            'z_min': float('inf'),
            'z_max': float('-inf'),
            'tools': set(),
            'estimated_time_min': 0.0,
            'is_imperial': False,
        }

        # Current position and feed rate
        current_x = 0.0
        current_y = 0.0
        current_z = 0.0
        current_feed = 0.0  # mm/min or in/min

        lines = self.gcode_content.splitlines()
        stats['line_count'] = len(lines)

        for line in lines:
            # Remove comments
            if ';' in line:
                line = line.split(';')[0]
            if '(' in line:
                line = re.sub(r'\([^)]*\)', '', line)

            line = line.strip().upper()
            if not line:
                continue

            # Check for units
            if 'G20' in line:
                stats['is_imperial'] = True
            elif 'G21' in line:
                stats['is_imperial'] = False

            # Check for tool changes
            tool_match = re.search(r'[MT](\d+)', line)
            if tool_match:
                tool_num = int(tool_match.group(1))
                if tool_num > 0:
                    stats['tools'].add(tool_num)

            # Parse movement commands
            if line.startswith('G0') or line.startswith('G1') or line.startswith('G00') or line.startswith('G01'):
                # Extract coordinates
                x_match = re.search(r'X([-+]?\d*\.?\d+)', line)
                y_match = re.search(r'Y([-+]?\d*\.?\d+)', line)
                z_match = re.search(r'Z([-+]?\d*\.?\d+)', line)
                f_match = re.search(r'F([-+]?\d*\.?\d+)', line)

                new_x = float(x_match.group(1)) if x_match else current_x
                new_y = float(y_match.group(1)) if y_match else current_y
                new_z = float(z_match.group(1)) if z_match else current_z

                # Update feed rate if present
                if f_match:
                    current_feed = float(f_match.group(1))

                # Calculate move distance and time for G1 (feed moves only)
                if (line.startswith('G1') or line.startswith('G01')) and current_feed > 0:
                    dx = new_x - current_x
                    dy = new_y - current_y
                    dz = new_z - current_z
                    distance = (dx**2 + dy**2 + dz**2) ** 0.5
                    time_min = distance / current_feed if current_feed > 0 else 0
                    stats['estimated_time_min'] += time_min

                # Update bounds
                stats['x_min'] = min(stats['x_min'], new_x)
                stats['x_max'] = max(stats['x_max'], new_x)
                stats['y_min'] = min(stats['y_min'], new_y)
                stats['y_max'] = max(stats['y_max'], new_y)
                stats['z_min'] = min(stats['z_min'], new_z)
                stats['z_max'] = max(stats['z_max'], new_z)

                # Update current position
                current_x = new_x
                current_y = new_y
                current_z = new_z

        # Handle case where no moves were found
        if stats['x_min'] == float('inf'):
            stats['x_min'] = stats['x_max'] = 0.0
            stats['y_min'] = stats['y_max'] = 0.0
            stats['z_min'] = stats['z_max'] = 0.0

        return stats


# Register the command
Gui.addCommand("FreeShapeoko_PostGcode", PostGcodeCommand())
