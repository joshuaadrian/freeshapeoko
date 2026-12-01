"""
FreeShapeoko Start Page

Custom start page shown when FreeShapeoko workbench is active.
Displays Shapeoko-relevant project types and recent files.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import os
from PySide import QtGui, QtCore


class StartPageWidget(QtGui.QWidget):
    """
    FreeShapeoko start page widget with project type cards and recent files.
    """
    
    def __init__(self, parent=None):
        super(StartPageWidget, self).__init__(parent)
        self.setup_ui()
    
    def setup_ui(self):
        """Create the start page UI."""
        # Main layout
        main_layout = QtGui.QVBoxLayout()
        main_layout.setSpacing(20)
        main_layout.setContentsMargins(40, 30, 40, 30)
        
        # Header
        header_layout = QtGui.QHBoxLayout()
        
        title = QtGui.QLabel("<h1>FreeShapeoko</h1>")
        title.setStyleSheet("QLabel { color: #2c5aa0; }")
        header_layout.addWidget(title)
        
        subtitle = QtGui.QLabel("Shapeoko CNC Workbench for FreeCAD")
        subtitle.setStyleSheet("QLabel { color: #666; font-size: 14px; margin-top: 10px; }")
        header_layout.addWidget(subtitle)
        header_layout.addStretch()
        
        main_layout.addLayout(header_layout)
        
        # Content area with scroll
        scroll_area = QtGui.QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setFrameShape(QtGui.QFrame.NoFrame)
        scroll_area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        
        content_widget = QtGui.QWidget()
        content_layout = QtGui.QVBoxLayout()
        content_layout.setSpacing(25)
        
        # New Project section
        new_section = QtGui.QLabel("<h2>Start a New Project</h2>")
        new_section.setStyleSheet("QLabel { color: #333; }")
        content_layout.addWidget(new_section)
        
        # Project type cards in a grid
        cards_layout = QtGui.QGridLayout()
        cards_layout.setSpacing(15)
        
        # 2D Carving Project card
        card_2d = self.create_project_card(
            "2D Carving Project",
            "Create or import 2D artwork for profile cuts and pockets",
            "#5cb85c",
            "2d_carving"
        )
        cards_layout.addWidget(card_2d, 0, 0)
        
        # 3D Carving Project card
        card_3d = self.create_project_card(
            "3D Carving Project",
            "Import 3D models for surfacing and 3D toolpaths",
            "#5bc0de",
            "3d_carving"
        )
        cards_layout.addWidget(card_3d, 0, 1)
        
        # V-Carve/Sign Project card
        card_vcarve = self.create_project_card(
            "V-Carve / Sign Project",
            "Text engraving and decorative V-bit carving",
            "#d9534f",
            "vcarve"
        )
        cards_layout.addWidget(card_vcarve, 1, 0)
        
        # Open File card
        card_open = self.create_project_card(
            "Open File",
            "Open an existing FreeCAD document",
            "#6c757d",
            "open"
        )
        cards_layout.addWidget(card_open, 1, 1)
        
        content_layout.addLayout(cards_layout)
        
        # Recent Files section
        recent_section = QtGui.QLabel("<h2>Recent Files</h2>")
        recent_section.setStyleSheet("QLabel { color: #333; }")
        content_layout.addWidget(recent_section)
        
        # Recent files list
        self.recent_files_widget = QtGui.QWidget()
        self.recent_files_layout = QtGui.QVBoxLayout()
        self.recent_files_layout.setSpacing(5)
        self.recent_files_widget.setLayout(self.recent_files_layout)
        content_layout.addWidget(self.recent_files_widget)
        
        self.populate_recent_files()
        
        # Spacer
        content_layout.addStretch()
        
        content_widget.setLayout(content_layout)
        scroll_area.setWidget(content_widget)
        
        main_layout.addWidget(scroll_area)
        
        self.setLayout(main_layout)
        
        # Apply light theme styling
        self.setStyleSheet("""
            QWidget {
                background-color: #f5f5f5;
                font-family: "Segoe UI", "Helvetica Neue", Arial, sans-serif;
            }
            QPushButton {
                background-color: white;
                border: 1px solid #ddd;
                border-radius: 8px;
                padding: 20px;
                text-align: left;
                font-size: 13px;
            }
            QPushButton:hover {
                border: 2px solid #4a90e2;
                background-color: #fafafa;
            }
            QPushButton:pressed {
                background-color: #e8e8e8;
            }
        """)
    
    def create_project_card(self, title, description, color, project_type):
        """
        Create a project type card button.
        
        Args:
            title: Card title
            description: Card description
            color: Accent color
            project_type: Project type identifier
        
        Returns:
            QPushButton configured as a card
        """
        card = QtGui.QPushButton()
        card.setMinimumHeight(120)
        card.setMaximumWidth(350)
        card.setCursor(QtCore.Qt.PointingHandCursor)
        
        # Card content
        layout = QtGui.QVBoxLayout()
        
        # Title with color accent
        title_label = QtGui.QLabel(f"<b style='color: {color}; font-size: 16px;'>{title}</b>")
        layout.addWidget(title_label)
        
        # Description
        desc_label = QtGui.QLabel(description)
        desc_label.setWordWrap(True)
        desc_label.setStyleSheet("QLabel { color: #666; font-size: 12px; }")
        layout.addWidget(desc_label)
        
        layout.addStretch()
        
        card.setLayout(layout)
        
        # Connect to handler
        if project_type == "open":
            card.clicked.connect(self.open_file)
        else:
            card.clicked.connect(lambda: self.create_project(project_type))
        
        return card
    
    def create_project(self, project_type):
        """
        Open the New Project dialog with the specified type preselected.
        
        Args:
            project_type: "2d_carving", "3d_carving", or "vcarve"
        """
        try:
            import FreeCADGui as Gui
            Gui.runCommand("FreeShapeoko_NewProject")
            # TODO: Preselect the project type in the dialog
            # This would require modifying the NewProjectDialog to accept
            # an initial selection parameter
        except Exception as e:
            try:
                import FreeCAD as App
                App.Console.PrintError(f"Error creating project: {e}\n")
            except:
                pass
    
    def open_file(self):
        """Open the file dialog."""
        try:
            import FreeCADGui as Gui
            Gui.runCommand("Std_Open")
        except Exception as e:
            try:
                import FreeCAD as App
                App.Console.PrintError(f"Error opening file: {e}\n")
            except:
                pass
    
    def populate_recent_files(self):
        """Populate the recent files list from FreeCAD preferences."""
        try:
            import FreeCAD as App
            
            # Clear existing items
            while self.recent_files_layout.count():
                child = self.recent_files_layout.takeAt(0)
                if child.widget():
                    child.widget().deleteLater()
            
            # Get recent files from FreeCAD parameters
            param_group = App.ParamGet("User parameter:BaseApp/Preferences/RecentFiles")
            
            # FreeCAD stores recent files as RecentFile0, RecentFile1, etc.
            recent_files = []
            for i in range(10):  # Check up to 10 recent files
                file_path = param_group.GetString(f"RecentFile{i}", "")
                if file_path and os.path.exists(file_path):
                    recent_files.append(file_path)
            
            if not recent_files:
                # No recent files
                no_files = QtGui.QLabel("<i>No recent files</i>")
                no_files.setStyleSheet("QLabel { color: #999; font-size: 12px; }")
                self.recent_files_layout.addWidget(no_files)
            else:
                # Add recent file buttons
                for file_path in recent_files[:5]:  # Show up to 5
                    file_btn = self.create_recent_file_button(file_path)
                    self.recent_files_layout.addWidget(file_btn)
        
        except Exception as e:
            # If we can't get recent files, just show nothing
            try:
                import FreeCAD as App
                App.Console.PrintLog(f"Could not load recent files: {e}\n")
            except:
                pass
    
    def create_recent_file_button(self, file_path):
        """
        Create a button for a recent file.
        
        Args:
            file_path: Full path to the file
        
        Returns:
            QPushButton for the recent file
        """
        file_name = os.path.basename(file_path)
        file_dir = os.path.dirname(file_path)
        
        btn = QtGui.QPushButton()
        btn.setCursor(QtCore.Qt.PointingHandCursor)
        btn.setStyleSheet("""
            QPushButton {
                background-color: white;
                border: 1px solid #e0e0e0;
                border-radius: 4px;
                padding: 10px 15px;
                text-align: left;
            }
            QPushButton:hover {
                border: 1px solid #4a90e2;
                background-color: #fafafa;
            }
        """)
        
        layout = QtGui.QVBoxLayout()
        layout.setSpacing(2)
        
        name_label = QtGui.QLabel(f"<b>{file_name}</b>")
        name_label.setStyleSheet("QLabel { font-size: 13px; }")
        layout.addWidget(name_label)
        
        # Truncate path if too long
        display_path = file_dir
        if len(display_path) > 60:
            display_path = "..." + display_path[-57:]
        
        path_label = QtGui.QLabel(display_path)
        path_label.setStyleSheet("QLabel { color: #666; font-size: 11px; }")
        layout.addWidget(path_label)
        
        btn.setLayout(layout)
        btn.clicked.connect(lambda: self.open_recent_file(file_path))
        
        return btn
    
    def open_recent_file(self, file_path):
        """
        Open a recent file.
        
        Args:
            file_path: Path to the file to open
        """
        try:
            import FreeCAD as App
            App.openDocument(file_path)
        except Exception as e:
            try:
                import FreeCAD as App
                App.Console.PrintError(f"Error opening file {file_path}: {e}\n")
            except:
                pass


def show_start_page():
    """
    Show or raise the FreeShapeoko start page in the MDI area.
    
    Returns:
        StartPageWidget instance or None if failed
    """
    try:
        import FreeCADGui as Gui
        
        mdi = Gui.getMainWindow().findChild(QtGui.QMdiArea)
        if not mdi:
            return None
        
        # Check if our start page already exists
        for window in mdi.subWindowList():
            widget = window.widget()
            if isinstance(widget, StartPageWidget):
                # Already exists, just raise it
                mdi.setActiveSubWindow(window)
                return widget
        
        # Create new start page
        start_page = StartPageWidget()
        sub_window = mdi.addSubWindow(start_page)
        sub_window.setWindowTitle("FreeShapeoko Start")
        sub_window.showMaximized()
        
        return start_page
    
    except Exception as e:
        try:
            import FreeCAD as App
            App.Console.PrintError(f"Error showing start page: {e}\n")
        except:
            pass
        return None


def hide_stock_start_page():
    """
    Hide or minimize the stock FreeCAD Start page.
    
    Returns:
        bool: True if stock start page was found and hidden
    """
    try:
        import FreeCADGui as Gui
        
        mdi = Gui.getMainWindow().findChild(QtGui.QMdiArea)
        if not mdi:
            return False
        
        # Look for the stock Start page
        for window in mdi.subWindowList():
            if window.windowTitle() == "Start":
                # Minimize or hide it
                window.showMinimized()
                return True
        
        return False
    
    except Exception:
        return False


def restore_stock_start_page():
    """
    Restore the stock FreeCAD Start page if it was hidden.
    
    Returns:
        bool: True if stock start page was found and restored
    """
    try:
        import FreeCADGui as Gui
        
        mdi = Gui.getMainWindow().findChild(QtGui.QMdiArea)
        if not mdi:
            return False
        
        # Look for the stock Start page
        for window in mdi.subWindowList():
            if window.windowTitle() == "Start":
                # Restore it
                if window.isMinimized():
                    window.showNormal()
                return True
        
        return False
    
    except Exception:
        return False
