"""
Post and Save G-code Command

Runs the FreeShapeoko GRBL post-processor with preflight checks,
validates toolpaths against machine bounds, and saves G-code.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui, QtCore

import sys
import freeshapeoko_path
sys.path.insert(0, freeshapeoko_path.mod_path())

from machine_profiles import get_profile_manager


class PostGcodeCommand:
    """
    Command to post-process and save G-code with preflight checks.
    """

    def GetResources(self):
        """Return command resources."""
        import freeshapeoko_path
        icon_path = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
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

        # Post-process
        success = self._post_process(job, output_file)
        
        if success:
            QtGui.QMessageBox.information(
                None,
                "G-code Saved",
                f"G-code successfully saved to:\n{output_file}\n\n"
                f"File size: {os.path.getsize(output_file)} bytes"
            )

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

        filepath, _ = QtGui.QFileDialog.getSaveFileName(
            None,
            "Save G-code",
            default_file,
            "G-code Files (*.nc *.gcode *.tap);;All Files (*.*)"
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
                with open(output_file, 'w') as f:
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


# Register the command
Gui.addCommand("FreeShapeoko_PostGcode", PostGcodeCommand())
