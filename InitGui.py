"""
FreeShapeoko GUI initialization

This module sets up the FreeShapeoko workbench GUI components.
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import os
import sys
import FreeCAD as App
import FreeCADGui as Gui
from PySide import QtGui


class FreeShapeokoWorkbench(Gui.Workbench):
    """
    FreeShapeoko workbench for enhanced Shapeoko CNC workflow in FreeCAD
    """

    MenuText = "FreeShapeoko"
    ToolTip = "Shapeoko CNC integration workbench"

    def __init__(self):
        """Initialize the workbench."""
        # Import path helper (works with FreeCAD's exec() loading)
        import freeshapeoko_path
        self.__class__.Icon = freeshapeoko_path.resource_path("Resources", "icons", "FreeShapeoko.svg")
        self._is_activated = False  # Track activation state to prevent double-activation

    def Initialize(self):
        """
        This function is called when the workbench is first activated.
        """
        # Use absolute imports (relative imports fail with FreeCAD's exec loading)
        import freeshapeoko_path
        mod_path = freeshapeoko_path.mod_path()
        if mod_path not in sys.path:
            sys.path.insert(0, mod_path)

        try:
            # Install post-processor into FreeCAD's macro directory
            # (required for FreeCAD 1.1+ to find custom post-processors)
            self._install_post_processor()

            # Import commands module (which imports all submodules)
            import commands

            # Get command lists
            toolbar_commands = commands.get_toolbar_commands()
            menu_commands = commands.get_menu_commands()

            # Set up UI
            self.appendToolbar("FreeShapeoko Draw", commands.get_draw_commands())
            self.appendToolbar("FreeShapeoko Edit", commands.get_edit_commands())
            self.appendToolbar("FreeShapeoko Tools", toolbar_commands)
            self.appendMenu("FreeShapeoko", menu_commands)
            self.appendMenu(["FreeShapeoko", "Draw"], commands.get_draw_commands())
            self.appendMenu(["FreeShapeoko", "Edit"], commands.get_edit_commands())
            self._log_missing_commands(commands.get_draw_commands() + commands.get_edit_commands())

            App.Console.PrintLog("FreeShapeoko workbench initialized successfully\n")

        except SyntaxError as e:
            # Syntax errors indicate Python version incompatibility
            App.Console.PrintError(
                "FreeShapeoko initialization failed: Python syntax error.\n"
                "This may indicate a Python version incompatibility.\n"
                f"Error: {e}\n"
            )
            import traceback
            App.Console.PrintError(traceback.format_exc())
            # Re-raise to prevent partial initialization
            raise

        except Exception as e:
            App.Console.PrintError(f"Error initializing FreeShapeoko: {e}\n")
            import traceback
            App.Console.PrintError(traceback.format_exc())
            # Re-raise to prevent partial initialization
            raise

    def _log_missing_commands(self, names):
        """Report commands listed on a toolbar or menu that never registered."""
        try:
            registered = set(Gui.listCommands())
        except Exception:
            return
        missing = [n for n in names if n and n != "Separator" and n not in registered]
        if missing:
            App.Console.PrintError(
                "FreeShapeoko: these commands were added to the toolbar but are not "
                "registered, so the buttons will not appear: %s\n" % ", ".join(missing)
            )

    def _install_post_processor(self):
        """
        Install the FreeShapeoko post-processor into FreeCAD's macro directory.

        FreeCAD 1.1+ only finds post-processors via Path.Preferences.searchPathsPost(),
        which includes the user macro directory. Install our post there via symlink
        (fallback to copy), and refresh if stale.
        """
        import freeshapeoko_path
        import shutil

        try:
            # Source post-processor file
            source_post = freeshapeoko_path.resource_path("post", "freeshapeoko_grbl_post.py")

            if not os.path.exists(source_post):
                App.Console.PrintWarning(
                    f"FreeShapeoko post-processor not found at {source_post}\n"
                )
                return

            # Target directory: user macro dir
            macro_dir = App.getUserMacroDir(True)
            target_post = os.path.join(macro_dir, "freeshapeoko_grbl_post.py")

            # Check if target exists and is current
            needs_install = True
            if os.path.exists(target_post) or os.path.islink(target_post):
                # Check if it's stale (different modification time or size)
                try:
                    source_stat = os.stat(source_post)
                    target_stat = os.stat(target_post)

                    # If symlink points to our source, or file is identical, skip
                    if os.path.islink(target_post):
                        if os.readlink(target_post) == source_post:
                            needs_install = False
                    elif (source_stat.st_mtime == target_stat.st_mtime and
                          source_stat.st_size == target_stat.st_size):
                        needs_install = False
                except (OSError, AttributeError):
                    # Broken symlink or stat error, reinstall
                    needs_install = True

            if needs_install:
                # Remove old version if exists
                if os.path.exists(target_post) or os.path.islink(target_post):
                    try:
                        os.remove(target_post)
                    except OSError as e:
                        App.Console.PrintWarning(
                            f"Could not remove old post-processor: {e}\n"
                        )

                # Try symlink first (preserves updates), fallback to copy
                try:
                    os.symlink(source_post, target_post)
                    App.Console.PrintLog(
                        f"Installed FreeShapeoko post-processor (symlink) to {macro_dir}\n"
                    )
                except (OSError, NotImplementedError, AttributeError):
                    # Symlink failed (Windows without admin, or not supported)
                    # Fall back to copy
                    try:
                        shutil.copy2(source_post, target_post)
                        App.Console.PrintLog(
                            f"Installed FreeShapeoko post-processor (copy) to {macro_dir}\n"
                        )
                    except (OSError, IOError) as e:
                        App.Console.PrintWarning(
                            f"Could not install post-processor: {e}\n"
                        )
                        return

        except Exception as e:
            App.Console.PrintWarning(
                f"Error installing post-processor: {e}\n"
            )

    def Activated(self):
        """
        Called when the workbench is activated (switched to).
        """
        import freeshapeoko_path

        # Prevent double activation using truly shared guard
        # (FreeCAD execs InitGui.py, so module-level globals don't persist)
        if freeshapeoko_path.get_activation_state():
            # Already activated - log stack trace to find second caller
            App.Console.PrintWarning("FreeShapeoko Activated() called twice - ignoring\n")
            import traceback
            App.Console.PrintLog("".join(traceback.format_stack()))
            return

        # FreeCAD's startup autoload does Activated -> Deactivated -> Activated within the same
        # second on the same instance. Redo the state-restoring work, but only log once.
        import time
        now = time.monotonic()
        bounce = (now - getattr(freeshapeoko_path, "_last_activated_at", -100.0)) < 3.0
        freeshapeoko_path._last_activated_at = now
        say = App.Console.PrintLog if bounce else App.Console.PrintMessage
        freeshapeoko_path.set_activation_state(True)
        self._is_activated = True
        try:
            from freeshapeoko_version import __version__ as _fs_version
        except Exception:
            _fs_version = "?"
        say("FreeShapeoko %s workbench activated\n" % _fs_version)

        # Apply toolbar visibility settings
        try:
            from commands.toolbar_visibility import apply_toolbar_visibility_on_activation
            apply_toolbar_visibility_on_activation()
        except Exception as e:
            App.Console.PrintLog(f"Could not apply toolbar visibility: {e}\n")

        # Quiet update check (badge on the Check for Updates button only; never a popup)
        try:
            from commands.update_command import start_background_checks
            start_background_checks()
        except Exception as e:
            App.Console.PrintLog(f"Could not start the update check: {e}\n")

        # Set up workbench persistence if enabled
        try:
            from preferences_manager import get_preferences_manager
            prefs = get_preferences_manager()
            prefs.setup_autoload()

            # Set up light theme if enabled
            theme_status = prefs.setup_light_theme()
            if "applied" in theme_status.lower():
                say(f"FreeShapeoko: {theme_status}\n")
        except Exception as e:
            App.Console.PrintLog(f"Could not set up autoload or theme: {e}\n")

        # Show simplified workflow panel if enabled
        try:
            import shapeoko_mode
            if shapeoko_mode.is_simplified_mode():
                # Note: In a full implementation, this would dock the panel
                # For now, we just log that it would be shown
                say("Simplified mode is enabled\n")

                # Show FreeShapeoko start page
                try:
                    import start_page
                    # Only show/raise the start page when no project is open,
                    # so switching workbenches keeps the current project tab.
                    if not App.listDocuments():
                        start_page.show_start_page()
                    # Hide stock start page in simplified mode
                    start_page.hide_stock_start_page()
                except Exception as e:
                    App.Console.PrintLog(f"Could not show start page: {e}\n")

                # Optionally intercept Std_New (Cmd+N) to show our project dialog
                # This only happens in simplified mode
                self._setup_new_command_override()
        except Exception as e:
            App.Console.PrintError(f"Error activating Shapeoko mode: {e}\n")

    def Deactivated(self):
        """
        Called when the workbench is deactivated (switched away from).
        """
        import freeshapeoko_path

        # Reset activation flags (both instance and shared)
        freeshapeoko_path.set_activation_state(False)
        self._is_activated = False

        # Restore default Std_New behavior when leaving the workbench
        try:
            self._restore_new_command_override()
        except Exception as e:
            App.Console.PrintError(f"Error restoring Std_New: {e}\n")

        # Restore stock start page when leaving the workbench
        try:
            import shapeoko_mode
            if shapeoko_mode.is_simplified_mode():
                import start_page
                start_page.restore_stock_start_page()
        except Exception as e:
            App.Console.PrintLog(f"Could not restore start page: {e}\n")

        # Restore previous theme when leaving the workbench (if preference is set)
        try:
            from preferences_manager import get_preferences_manager
            prefs = get_preferences_manager()
            if prefs.get_use_light_theme() and prefs.get_previous_stylesheet() is not None:
                theme_status = prefs.restore_theme()
                App.Console.PrintLog(f"FreeShapeoko: {theme_status}\n")
        except Exception as e:
            App.Console.PrintLog(f"Could not restore theme: {e}\n")

    def ContextMenu(self, recipient):
        """
        Right-click context menu setup.
        """

    def GetClassName(self):
        """
        Return the C++ class name.
        """
        return "Gui::PythonWorkbench"

    def _setup_new_command_override(self):
        """
        Set up Cmd+N / Std_New interception to show FreeShapeoko project dialog.
        Only active while this workbench is active and simplified mode is on.
        """
        try:
            import shapeoko_mode
            if not shapeoko_mode.is_simplified_mode():
                return

            # Try to find and override the Std_New action
            # This is experimental and may not work on all FreeCAD versions
            mw = Gui.getMainWindow()
            if mw:
                # Find the Std_New action by objectName only (not text)
                for action in mw.findChildren(QtGui.QAction):
                    if action.objectName() == "Std_New":
                        if not hasattr(self, "_original_new_handler"):
                            # Store original connections
                            self._original_new_handler = action
                            self._original_new_enabled = action.isEnabled()

                            # Disconnect original and connect ours
                            try:
                                action.triggered.disconnect()
                            except Exception:
                                pass  # May not have been connected

                            action.triggered.connect(self._on_new_triggered)
                            App.Console.PrintLog("FreeShapeoko: Std_New override installed\n")
                        break
        except Exception as e:
            # This is optional functionality, so don't fail if it doesn't work
            App.Console.PrintLog(f"Could not override Std_New (optional): {e}\n")

    def _restore_new_command_override(self):
        """
        Restore the original Std_New behavior when leaving the workbench.
        """
        try:
            if hasattr(self, "_original_new_handler"):
                action = self._original_new_handler
                try:
                    action.triggered.disconnect()
                except Exception:
                    pass

                # Re-trigger original command
                # Note: We can't fully restore the original connection,
                # but FreeCAD will handle Std_New normally after disconnect
                delattr(self, "_original_new_handler")
                App.Console.PrintLog("FreeShapeoko: Std_New override removed\n")
        except Exception as e:
            App.Console.PrintLog(f"Could not restore Std_New: {e}\n")

    def _on_new_triggered(self):
        """
        Called when Cmd+N is pressed in simplified mode.
        Shows the FreeShapeoko project dialog instead of default File > New.
        """
        try:
            import shapeoko_mode
            if shapeoko_mode.is_simplified_mode():
                Gui.runCommand("FreeShapeoko_NewProject")
            else:
                # If simplified mode is off, use default behavior
                Gui.runCommand("Std_New")
        except Exception as e:
            App.Console.PrintError(f"Error in new command override: {e}\n")
            # Fall back to default
            Gui.runCommand("Std_New")


# Register the workbench
Gui.addWorkbench(FreeShapeokoWorkbench())

# Make toolpaths created by FreeShapeoko wizards visible in opened documents
try:
    from commands.op_view import install_observer, repair_document
    install_observer()
    for _d in App.listDocuments().values():
        repair_document(_d)
except Exception as _e:
    App.Console.PrintLog(f"FreeShapeoko: toolpath display repair unavailable: {_e}\n")

# Prevent or repair 'creation of box failed' when a saved job has no stock
# or an unusable model (empty sketch, zero-height box).
try:
    import job_setup
    job_setup.install_restore_hooks()
    try:
        import cam_ops
        cam_ops.patch_bound_execute()
    except Exception:
        pass
    for _d in App.listDocuments().values():
        job_setup.repair_document_jobs(_d)
except Exception as _e:
    App.Console.PrintLog(f"FreeShapeoko: job stock repair unavailable: {_e}\n")
