"""
Integration tests for FreeShapeoko with real FreeCAD 1.1

This test suite requires FreeCAD 1.1+ to be installed and importable.
Run with: FreeCADCmd tests/test_integration_freecad.py

Tests verify that:
1. Jobs can be created programmatically
2. Profile operations work with our tool library
3. Pocket operations work with our tool library
4. G-code can be generated via freeshapeoko_grbl post-processor
5. Generated G-code contains expected commands
"""

# SPDX-License-Identifier: LGPL-2.1-or-later

import sys
import os
import unittest
import tempfile
import math
import shutil

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import FreeCAD as App
    import Part
    FREECAD_AVAILABLE = True
except ImportError:
    FREECAD_AVAILABLE = False
    print("FreeCAD not available - integration tests will be skipped")
    print("Install FreeCAD 1.1+ or run with: FreeCADCmd tests/test_integration_freecad.py")


def create_tool_controller(doc, job, name, tool_number, shape_file, diameter_mm, flutes=2, **kwargs):
    """
    Create a ToolController using ToolBit.from_dict (FreeCAD 1.1 proven recipe).

    Args:
        doc: FreeCAD document
        job: Path Job object
        name: Tool name
        tool_number: Tool number (1, 2, etc.)
        shape_file: Shape file (endmill.fcstd, ballend.fcstd, v-bit.fcstd, etc.)
        diameter_mm: Diameter in millimeters
        flutes: Number of flutes (required for attach)
        **kwargs: Additional parameters (angle, tip_diameter for V-bits)

    Returns:
        ToolController object
    """
    from Path.Tool.toolbit.models.base import ToolBit
    from Path.Tool import Controller as PathToolController

    # Build parameter dict with UNIT STRINGS
    params = {
        "Diameter": f"{diameter_mm} mm",
        "Flutes": flutes,
    }

    # Add shape-specific parameters
    if "angle" in kwargs:
        params["CuttingEdgeAngle"] = f"{kwargs['angle']} °"
    if "tip_diameter" in kwargs:
        params["TipDiameter"] = f"{kwargs['tip_diameter']} mm"

    # Create ToolBit from dict
    tb = ToolBit.from_dict({
        "name": name,
        "shape": shape_file,
        "parameter": params,
        "attribute": {}
    })

    # Attach to document
    tool = tb.attach_to_doc(doc=doc)

    # Create tool controller with the tool
    tc = PathToolController.Create(name, tool=tool, toolNumber=tool_number)
    tc.SpindleSpeed = kwargs.get("spindle_speed", 18000)
    tc.HorizFeed = kwargs.get("horiz_feed", 1500)
    tc.VertFeed = kwargs.get("vert_feed", 500)

    return tc


def patch_user_input_for_tc(tc):
    """
    Context manager to patch PathUtils.UserInput during operation creation.

    Workaround for PathUtils.findToolController bug in FreeCAD 1.1.3/1.1.4:
    With 2+ tool controllers, headless operation Create crashes trying to pop
    a chooser dialog. This patches UserInput to return the specified TC.

    Usage:
        with patch_user_input_for_tc(my_tc):
            op = Profile.Create("Profile", obj=None, parentJob=job)
    """
    class PatchContext:
        def __init__(self, tc_to_return):
            self.tc = tc_to_return
            self.original_user_input = None

        def __enter__(self):
            try:
                from PathScripts import PathUtils
                if hasattr(PathUtils, "UserInput"):
                    self.original_user_input = PathUtils.UserInput

                    # Create a mock UserInput that returns our TC
                    tc = self.tc

                    class MockUserInput:
                        @staticmethod
                        def selectedToolController():
                            return tc

                    PathUtils.UserInput = MockUserInput
            except (ImportError, AttributeError):
                pass
            return self

        def __exit__(self, exc_type, exc_val, exc_tb):
            if self.original_user_input is not None:
                try:
                    from PathScripts import PathUtils
                    PathUtils.UserInput = self.original_user_input
                except Exception:
                    pass
            return False

    return PatchContext(tc)


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestJobCreation(unittest.TestCase):
    """Test creating Path Jobs programmatically."""

    def setUp(self):
        """Create a test document."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

    def tearDown(self):
        """Clean up test document and temp files."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_create_job_with_stock(self):
        """Test creating a job with stock dimensions."""
        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
        except ImportError:
            self.skipTest("Path.Main modules not available")

        # Create placeholder box
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder = self.doc.addObject("Part::Box", "StockPlaceholder")
        placeholder.Length = 300
        placeholder.Width = 300
        placeholder.Height = 20
        placeholder.Placement.Base = App.Vector(0, 0, -20)
        self.doc.recompute()

        # Create job
        job = PathJob.Create("TestJob", [placeholder])
        self.assertIsNotNone(job, "Job creation failed")
        self.assertTrue(hasattr(job, "Stock"), "Job has no Stock property")

        # Remove default stock and create explicit stock
        if job.Stock:
            self.doc.removeObject(job.Stock.Name)

        # Create new stock with exact dimensions
        # Stock from (0,0,-20) to (300,300,0) - top at Z=0
        extent = App.Vector(300, 300, 20)
        placement = App.Placement(App.Vector(0, 0, -20), App.Rotation())
        job.Stock = PathStock.CreateBox(job, extent, placement)

        self.assertIsNotNone(job.Stock, "Stock creation failed")
        self.doc.recompute()

        # Verify stock dimensions
        self.assertAlmostEqual(job.Stock.Length.Value, 300, places=1)
        self.assertAlmostEqual(job.Stock.Width.Value, 300, places=1)
        self.assertAlmostEqual(job.Stock.Height.Value, 20, places=1)


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestProfileOperation(unittest.TestCase):
    """Test creating Profile operations."""

    def setUp(self):
        """Create a test document with job."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

        # Create job
        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
        except ImportError:
            self.skipTest("Path.Main modules not available")

        # Create placeholder and job
        placeholder = self.doc.addObject("Part::Box", "Placeholder")
        placeholder.Length = 100
        placeholder.Width = 100
        placeholder.Height = 10
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()

        self.job = PathJob.Create("TestJob", [placeholder])
        extent = App.Vector(100, 100, 10)
        # Stock from (0,0,-10) to (100,100,0) - top at Z=0
        placement = App.Placement(App.Vector(0, 0, -10), App.Rotation())
        self.job.Stock = PathStock.CreateBox(self.job, extent, placement)
        self.doc.recompute()

    def tearDown(self):
        """Clean up."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_create_profile_operation(self):
        """Test creating a Profile operation with parentJob."""
        try:
            from Path.Op.Profile import Create as ProfileCreate
            from Path.Tool import Controller as PathToolController  # noqa: F401
        except ImportError:
            self.skipTest("Path.Op.Profile not available")

        # Create TWO tool controllers to test PathUtils.findToolController bug fix
        # Job.Create adds a default TC, so with 2+ TCs headless op creation would crash
        tc1 = create_tool_controller(
            self.doc, self.job, "TC: 1/8 EM", 1, "endmill.fcstd", 3.175,
            spindle_speed=18000, horiz_feed=1000, vert_feed=300
        )

        tc2 = create_tool_controller(
            self.doc, self.job, "TC: 1/4 EM", 2, "endmill.fcstd", 6.35,
            spindle_speed=18000, horiz_feed=1500, vert_feed=500
        )

        self.job.Tools.Group = self.job.Tools.Group + [tc1, tc2]
        self.doc.recompute()

        # Create closed rectangle sketch
        sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        pts = [App.Vector(10, 10, 0), App.Vector(90, 10, 0),
               App.Vector(90, 90, 0), App.Vector(10, 90, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]))
        self.doc.recompute()

        # Use the second TC (1/4") for this operation
        # Patch UserInput to avoid PathUtils.findToolController crash with 2+ TCs
        with patch_user_input_for_tc(tc2):
            profile_op = ProfileCreate("TestProfile", obj=None, parentJob=self.job)

        self.assertIsNotNone(profile_op, "Profile operation creation failed")

        # Set base with explicit edge names
        profile_op.Base = [(sketch, ("Edge1", "Edge2", "Edge3", "Edge4"))]

        # Clear expressions before setting depth values
        # New operations carry expressions that override manual values
        profile_op.setExpression("StartDepth", None)
        profile_op.setExpression("FinalDepth", None)
        profile_op.setExpression("StepDown", None)

        # Set depth parameters (now that expressions are cleared)
        # Stock top is Z=0, cut down to Z=-5
        profile_op.StartDepth = 0.0  # Start at stock top
        profile_op.FinalDepth = -5.0  # Cut 5mm deep (negative = below stock top)
        profile_op.StepDown = 2.5     # 2.5mm per pass (expect 2 passes)
        profile_op.Side = "Outside"
        profile_op.ToolController = tc2  # Use the 1/4" endmill

        # Add to job explicitly via Proxy
        if hasattr(self.job, "Proxy") and hasattr(self.job.Proxy, "addOperation"):
            self.job.Proxy.addOperation(profile_op, before=None)
        else:
            self.job.Operations.Group = self.job.Operations.Group + [profile_op]

        self.doc.recompute()

        # DIAGNOSTIC: Print depth values after recompute
        print("\n[Profile Op Diagnostics]")
        print(f"  StartDepth: {profile_op.StartDepth}")
        print(f"  FinalDepth: {profile_op.FinalDepth}")
        print(f"  StepDown: {profile_op.StepDown}")
        print(f"  Path.Commands: {len(profile_op.Path.Commands)}")
        if len(profile_op.Path.Commands) > 0:
            # Show first few commands
            print(f"  First 5 commands: {[(cmd.Name, cmd.Parameters) for cmd in profile_op.Path.Commands[:5]]}")

        # Verify operation was added
        self.assertIn(profile_op, self.job.Operations.Group)

        # Verify operation has path commands
        self.assertGreater(len(profile_op.Path.Commands), 0, "Profile has no path commands")

        # Verify depth parameters are correct after recompute
        # Compare .Value property to avoid "Unit mismatch" error with Quantity objects
        self.assertAlmostEqual(profile_op.StartDepth.Value, 0.0, places=2,
                               msg="StartDepth should be 0 (stock top)")
        self.assertAlmostEqual(profile_op.FinalDepth.Value, -5.0, places=2,
                               msg="FinalDepth should be -5.0 (5mm below stock top)")

        # Verify tool diameter is correct (not default 5mm)
        if hasattr(tc2, "Tool") and tc2.Tool and hasattr(tc2.Tool, "Diameter"):
            self.assertAlmostEqual(tc2.Tool.Diameter, 6.35, places=2,
                                   msg="Tool diameter should be 6.35mm (1/4\"), not default 5mm")


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestPocketOperation(unittest.TestCase):
    """Test creating Pocket operations."""

    def setUp(self):
        """Create a test document with job."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

        # Create job
        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
        except ImportError:
            self.skipTest("Path.Main modules not available")

        placeholder = self.doc.addObject("Part::Box", "Placeholder")
        placeholder.Length = 100
        placeholder.Width = 100
        placeholder.Height = 10
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()

        self.job = PathJob.Create("TestJob", [placeholder])
        extent = App.Vector(100, 100, 10)
        # Stock from (0,0,-10) to (100,100,0) - top at Z=0
        placement = App.Placement(App.Vector(0, 0, -10), App.Rotation())
        self.job.Stock = PathStock.CreateBox(self.job, extent, placement)
        self.doc.recompute()

    def tearDown(self):
        """Clean up."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_create_pocket_operation(self):
        """Test creating a Pocket operation with parentJob."""
        try:
            # Use PocketShape (2D pocket), not Pocket (3D pocket)
            from Path.Op.PocketShape import Create as PocketCreate
            from Path.Tool import Controller as PathToolController  # noqa: F401
        except ImportError:
            self.skipTest("Path.Op.PocketShape not available")

        # Create TWO tool controllers to test PathUtils.findToolController bug fix
        tc1 = create_tool_controller(
            self.doc, self.job, "TC: 1/8 EM", 1, "endmill.fcstd", 3.175,
            spindle_speed=18000, horiz_feed=1000, vert_feed=300
        )

        tc2 = create_tool_controller(
            self.doc, self.job, "TC: 1/4 EM", 2, "endmill.fcstd", 6.35,
            spindle_speed=18000, horiz_feed=1500, vert_feed=500
        )

        self.job.Tools.Group = self.job.Tools.Group + [tc1, tc2]
        self.doc.recompute()

        # Create a sketch first, then build face from it
        # PocketShape works best with face geometry built from sketch
        sketch = self.doc.addObject("Sketcher::SketchObject", "PocketSketch")
        pts = [App.Vector(30, 30, 0), App.Vector(70, 30, 0),
               App.Vector(70, 70, 0), App.Vector(30, 70, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]))
        self.doc.recompute()

        # Build face from sketch edges (as shown in probe)
        face_obj = self.doc.addObject("Part::Feature", "PocketFace")
        face_obj.Shape = Part.Face(Part.Wire(sketch.Shape.Edges))
        if face_obj.ViewObject:
            face_obj.ViewObject.Visibility = False  # Hide helper object
        self.doc.recompute()

        # Use the second TC (1/4") for this operation
        # Patch UserInput to avoid PathUtils.findToolController crash with 2+ TCs
        with patch_user_input_for_tc(tc2):
            pocket_op = PocketCreate("TestPocket", obj=None, parentJob=self.job)

        self.assertIsNotNone(pocket_op, "Pocket operation creation failed")

        # Set base to the face object (with tuple of face names)
        pocket_op.Base = [(face_obj, ("Face1",))]

        # Clear expressions before setting depth values
        pocket_op.setExpression("StartDepth", None)
        pocket_op.setExpression("FinalDepth", None)
        pocket_op.setExpression("StepDown", None)

        # Set depth parameters (now that expressions are cleared)
        # Stock top is Z=0, pocket down to Z=-5
        pocket_op.StartDepth = 0.0  # Start at stock top
        pocket_op.FinalDepth = -5.0  # Pocket 5mm deep (negative = below stock top)
        pocket_op.StepDown = 2.5     # 2.5mm per pass
        pocket_op.StepOver = 40      # 40% of tool diameter
        pocket_op.ToolController = tc2  # Use the 1/4" endmill

        # Add to job explicitly via Proxy
        if hasattr(self.job, "Proxy") and hasattr(self.job.Proxy, "addOperation"):
            self.job.Proxy.addOperation(pocket_op, before=None)
        else:
            self.job.Operations.Group = self.job.Operations.Group + [pocket_op]

        self.doc.recompute()

        # DIAGNOSTIC: Print depth values after recompute
        print("\n[Pocket Op Diagnostics]")
        print(f"  StartDepth: {pocket_op.StartDepth}")
        print(f"  FinalDepth: {pocket_op.FinalDepth}")
        print(f"  StepDown: {pocket_op.StepDown}")
        print(f"  StepOver: {pocket_op.StepOver}")
        print(f"  Path.Commands: {len(pocket_op.Path.Commands)}")
        if len(pocket_op.Path.Commands) > 0:
            print(f"  First 5 commands: {[(cmd.Name, cmd.Parameters) for cmd in pocket_op.Path.Commands[:5]]}")

        # Verify operation was added
        self.assertIn(pocket_op, self.job.Operations.Group)

        # Verify operation has path commands
        self.assertGreater(len(pocket_op.Path.Commands), 0, "Pocket has no path commands")

        # Verify depth parameters are correct after recompute
        # Compare .Value property to avoid "Unit mismatch" error with Quantity objects
        self.assertAlmostEqual(pocket_op.StartDepth.Value, 0.0, places=2,
                               msg="StartDepth should be 0 (stock top)")
        self.assertAlmostEqual(pocket_op.FinalDepth.Value, -5.0, places=2,
                               msg="FinalDepth should be -5.0 (5mm below stock top)")


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestToolController(unittest.TestCase):
    """Test creating Tool Controllers."""

    def setUp(self):
        """Create a test document with job."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
        except ImportError:
            self.skipTest("Path.Main modules not available")

        placeholder = self.doc.addObject("Part::Box", "Placeholder")
        placeholder.Length = 100
        placeholder.Width = 100
        placeholder.Height = 10
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()

        self.job = PathJob.Create("TestJob", [placeholder])
        extent = App.Vector(100, 100, 10)
        # Stock from (0,0,-10) to (100,100,0) - top at Z=0
        placement = App.Placement(App.Vector(0, 0, -10), App.Rotation())
        self.job.Stock = PathStock.CreateBox(self.job, extent, placement)
        self.doc.recompute()

    def tearDown(self):
        """Clean up."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_create_tool_controller(self):
        """Test creating a ToolController with FreeCAD 1.1 API."""
        try:
            from Path.Tool import Controller as PathToolController
        except ImportError:
            self.skipTest("Path.Tool.Controller not available")

        # Create tool controller using module-level function
        # Signature: Create(name, tool=None, toolNumber=1, assignViewProvider=True, assignTool=True)
        tc = PathToolController.Create(
            name="TC: 1/4 End Mill",
            tool=None,
            toolNumber=1
        )
        self.assertIsNotNone(tc, "ToolController creation failed")

        # Set properties
        tc.SpindleSpeed = 18000
        tc.HorizFeed = 1500
        tc.VertFeed = 500

        # Set tool properties if available
        if hasattr(tc, "Tool") and tc.Tool:
            if hasattr(tc.Tool, "Diameter"):
                tc.Tool.Diameter = 6.35  # 1/4"
            if hasattr(tc.Tool, "Flutes"):
                tc.Tool.Flutes = 2

        # Add to job's Tools group
        if hasattr(self.job, "Tools") and self.job.Tools:
            self.job.Tools.Group = self.job.Tools.Group + [tc]

        self.doc.recompute()

        # Verify tool was added
        self.assertEqual(tc.ToolNumber, 1)
        self.assertEqual(tc.SpindleSpeed, 18000)
        self.assertIn(tc, self.job.Tools.Group)


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestPostProcessor(unittest.TestCase):
    """Test G-code generation with freeshapeoko_grbl post-processor."""

    def setUp(self):
        """Create a test document with job and operation."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
            from Path.Op.Profile import Create as ProfileCreate
            from Path.Tool import Controller as PathToolController  # noqa: F401
        except ImportError:
            self.skipTest("Path modules not available")

        # Create job
        placeholder = self.doc.addObject("Part::Box", "Placeholder")
        placeholder.Length = 100
        placeholder.Width = 100
        placeholder.Height = 10
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()

        self.job = PathJob.Create("TestJob", [placeholder])
        extent = App.Vector(100, 100, 10)
        # Stock from (0,0,-10) to (100,100,0) - top at Z=0
        placement = App.Placement(App.Vector(0, 0, -10), App.Rotation())
        self.job.Stock = PathStock.CreateBox(self.job, extent, placement)

        # Set post-processor
        self.job.PostProcessor = "freeshapeoko_grbl"
        self.job.PostProcessorArgs = "--precision=4 --safe-z=10 --metric"

        # Create TWO tool controllers to test PathUtils.findToolController bug fix
        tc1 = create_tool_controller(
            self.doc, self.job, "TC: 1/8 EM", 1, "endmill.fcstd", 3.175,
            spindle_speed=18000, horiz_feed=1000, vert_feed=300
        )

        tc2 = create_tool_controller(
            self.doc, self.job, "TC: 1/4 EM", 2, "endmill.fcstd", 6.35,
            spindle_speed=18000, horiz_feed=1500, vert_feed=500
        )

        self.job.Tools.Group = self.job.Tools.Group + [tc1, tc2]
        self.doc.recompute()

        # Create closed rectangle sketch with explicit edges
        sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        pts = [App.Vector(20, 20, 0), App.Vector(80, 20, 0),
               App.Vector(80, 80, 0), App.Vector(20, 80, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]))
        self.doc.recompute()

        # Create profile operation with explicit edge names
        # Patch UserInput to avoid PathUtils.findToolController crash with 2+ TCs
        with patch_user_input_for_tc(tc2):
            profile_op = ProfileCreate("Profile", obj=None, parentJob=self.job)

        profile_op.Base = [(sketch, ("Edge1", "Edge2", "Edge3", "Edge4"))]

        # Clear expressions before setting depth values
        profile_op.setExpression("StartDepth", None)
        profile_op.setExpression("FinalDepth", None)
        profile_op.setExpression("StepDown", None)

        # Set depth parameters
        profile_op.StartDepth = 0.0  # Start at stock top
        profile_op.FinalDepth = -5.0  # Cut 5mm deep
        profile_op.StepDown = 2.5     # 2.5mm per pass
        profile_op.ToolController = tc2

        # Add to job
        if hasattr(self.job, "Proxy") and hasattr(self.job.Proxy, "addOperation"):
            self.job.Proxy.addOperation(profile_op, before=None)

        self.doc.recompute()

        # DIAGNOSTIC: Print post-processor test op values
        print("\n[PostProcessor Test Op Diagnostics]")
        print(f"  StartDepth: {profile_op.StartDepth}")
        print(f"  FinalDepth: {profile_op.FinalDepth}")
        print(f"  StepDown: {profile_op.StepDown}")
        print(f"  Path.Commands: {len(profile_op.Path.Commands)}")

    def tearDown(self):
        """Clean up."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_post_process_with_factory(self):
        """Test post-processing using PostProcessorFactory."""
        try:
            from Path.Post.Processor import PostProcessorFactory
        except ImportError:
            self.skipTest("Path.Post.Processor not available")

        # Set output file
        output_file = os.path.join(self.test_dir, "test_output.nc")
        self.job.PostProcessorOutputFile = output_file

        # Get post-processor instance
        post_processor = PostProcessorFactory.get_post_processor(
            self.job,
            self.job.PostProcessor
        )

        self.assertIsNotNone(post_processor, "Could not get post-processor")

        # Export G-code - returns list of (subpart, gcode) tuples
        post_data = post_processor.export()

        self.assertIsInstance(post_data, list, "export() should return a list")
        self.assertGreater(len(post_data), 0, "export() returned empty list")

        # Write G-code to file
        with open(output_file, 'w', encoding="utf-8") as f:
            for subpart, gcode in post_data:
                f.write(gcode)

        # Verify file was created
        self.assertTrue(os.path.exists(output_file), "G-code file not created")

        # Read and verify G-code content
        with open(output_file, 'r', encoding="utf-8") as f:
            gcode_content = f.read()

        self.assertGreater(len(gcode_content), 100, "G-code output too short")

        # Check for essential G-code elements
        self.assertTrue(
            "G21" in gcode_content or "G20" in gcode_content,
            f"Missing units declaration (G21/G20). Content: {gcode_content[:500]}"
        )
        self.assertIn("G90", gcode_content, "Missing G90 (absolute positioning)")
        self.assertTrue(
            "M2" in gcode_content or "M30" in gcode_content,
            "Missing program end (M2/M30)"
        )

        # Check for actual cutting moves
        self.assertTrue(
            " G1 " in gcode_content or " G01 " in gcode_content or "\nG1 " in gcode_content or gcode_content.startswith("G1 "),
            "Missing G1 feed moves (no actual cutting)"
        )

        # Check for negative Z (actual depth) - Z below stock top (0)
        self.assertIn("Z-", gcode_content, "Missing negative Z depth (no cutting depth)")

        # Check for tool change with INTEGER tool number (not T1.0)
        self.assertIn("M6 T2", gcode_content, "Missing M6 T2 tool change")
        self.assertNotIn("T1.", gcode_content, "Tool number should be integer (M6 T1), not float (T1.0)")

        # Check for spindle on after tool change
        self.assertIn("M3 S", gcode_content, "Missing M3 S (spindle on with speed)")

        # Check for feed rate on G1 moves
        # Find G1 lines and verify at least some have F
        g1_lines = [l for l in gcode_content.splitlines() if l.strip().startswith("G1 ") or l.strip().startswith("G01 ")]
        self.assertGreater(len(g1_lines), 0, "No G1 lines found")
        has_feed = any(" F" in line for line in g1_lines)
        self.assertTrue(has_feed, "G1 moves missing feed rate (F) - GRBL will error")

        # Check for safe moves
        self.assertIn("G0", gcode_content, "Missing rapid moves (G0)")

        # Verify no unsupported commands for GRBL
        self.assertNotIn("G43", gcode_content, "Contains unsupported G43")


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestImperialUnits(unittest.TestCase):
    """Test imperial units output."""

    def setUp(self):
        """Create a test document with job and operation."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
            from Path.Op.Profile import Create as ProfileCreate
            from Path.Tool import Controller as PathToolController  # noqa: F401
        except ImportError:
            self.skipTest("Path modules not available")

        # Create job
        placeholder = self.doc.addObject("Part::Box", "Placeholder")
        placeholder.Length = 100
        placeholder.Width = 100
        placeholder.Height = 10
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()

        self.job = PathJob.Create("TestJob", [placeholder])
        extent = App.Vector(100, 100, 10)
        # Stock from (0,0,-10) to (100,100,0) - top at Z=0
        placement = App.Placement(App.Vector(0, 0, -10), App.Rotation())
        self.job.Stock = PathStock.CreateBox(self.job, extent, placement)

        # Set post-processor to IMPERIAL
        self.job.PostProcessor = "freeshapeoko_grbl"
        self.job.PostProcessorArgs = "--precision=4 --safe-z=0.5 --imperial"

        # Create TWO tool controllers to test PathUtils.findToolController bug fix
        tc1 = create_tool_controller(
            self.doc, self.job, "TC: 1/8", 1, "endmill.fcstd", 3.175,
            spindle_speed=18000, horiz_feed=1000, vert_feed=300
        )

        tc2 = create_tool_controller(
            self.doc, self.job, "TC: 1/4", 2, "endmill.fcstd", 6.35,
            spindle_speed=18000, horiz_feed=1500, vert_feed=500
        )

        self.job.Tools.Group = self.job.Tools.Group + [tc1, tc2]
        self.doc.recompute()

        # Create closed rectangle sketch with explicit edges
        sketch = self.doc.addObject("Sketcher::SketchObject", "Sketch")
        pts = [App.Vector(20, 20, 0), App.Vector(80, 20, 0),
               App.Vector(80, 80, 0), App.Vector(20, 80, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]))
        self.doc.recompute()

        # Create profile operation with explicit edges and proper settings
        # Patch UserInput to avoid PathUtils.findToolController crash with 2+ TCs
        with patch_user_input_for_tc(tc2):
            profile_op = ProfileCreate("Profile", obj=None, parentJob=self.job)

        profile_op.Base = [(sketch, ("Edge1", "Edge2", "Edge3", "Edge4"))]

        # Clear expressions before setting depth values
        profile_op.setExpression("StartDepth", None)
        profile_op.setExpression("FinalDepth", None)
        profile_op.setExpression("StepDown", None)

        # Set depth parameters
        profile_op.StartDepth = 0.0  # Start at stock top
        profile_op.FinalDepth = -5.0  # Cut 5mm deep
        profile_op.StepDown = 2.5     # 2.5mm per pass
        profile_op.ToolController = tc2

        if hasattr(self.job, "Proxy") and hasattr(self.job.Proxy, "addOperation"):
            self.job.Proxy.addOperation(profile_op, before=None)
        else:
            self.job.Operations.Group = self.job.Operations.Group + [profile_op]

        self.doc.recompute()

        # DIAGNOSTIC: Print imperial op depth values
        print("\n[Imperial Profile Op Diagnostics]")
        print(f"  StartDepth: {profile_op.StartDepth}")
        print(f"  FinalDepth: {profile_op.FinalDepth}")
        print(f"  StepDown: {profile_op.StepDown}")
        print(f"  Path.Commands: {len(profile_op.Path.Commands)}")

    def tearDown(self):
        """Clean up."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_imperial_units(self):
        """Test that --imperial produces G20 with inch coordinates."""
        try:
            from Path.Post.Processor import PostProcessorFactory
        except ImportError:
            self.skipTest("Path.Post.Processor not available")

        # Set output file
        output_file = os.path.join(self.test_dir, "imperial_output.nc")
        self.job.PostProcessorOutputFile = output_file

        # Get post-processor instance
        post_processor = PostProcessorFactory.get_post_processor(self.job, self.job.PostProcessor)
        self.assertIsNotNone(post_processor)

        # Export G-code
        post_data = post_processor.export()
        with open(output_file, 'w', encoding="utf-8") as f:
            for subpart, gcode in post_data:
                f.write(gcode)

        # Read and verify
        with open(output_file, 'r', encoding="utf-8") as f:
            gcode_content = f.read()

        # Check for G20 (imperial)
        self.assertIn("G20", gcode_content, "Missing G20 for imperial units")

        # Check that coordinates are in inches (should be small values)
        # 100mm = 3.937in, 5mm = 0.197in
        # Look for decimal inch values
        self.assertTrue(
            any(coord in gcode_content for coord in ["X3.", "X0.", "Y3.", "Y0.", "Z-0."]),
            "Coordinates don't appear to be converted to inches"
        )

        # Check for proper tool change and spindle commands (uses TC2)
        self.assertIn("M6 T2", gcode_content, "Missing M6 T2 tool change (uses tc2)")
        self.assertNotIn("T2.", gcode_content, "Tool number should be integer")
        self.assertIn("M3 S", gcode_content, "Missing M3 S (spindle on)")

        # Check imperial safe Z (should be ~0.3937" for 10mm)
        # With --safe-z=0.5, SAFE_Z is 0.5*25.4=12.7mm, displays as 0.5"
        # Look for safe Z move in header
        self.assertTrue(
            any(("G0 Z0.5" in line or "G0 Z0.3937" in line) for line in gcode_content.splitlines()),
            "Imperial safe Z should be ~0.5\" (from --safe-z=0.5) or 0.3937\" (10mm default)"
        )

        # Check for feed rate on G1 moves
        g1_lines = [l for l in gcode_content.splitlines() if l.strip().startswith("G1 ")]
        self.assertGreater(len(g1_lines), 0, "No G1 lines found")
        has_feed = any(" F" in line for line in g1_lines)
        self.assertTrue(has_feed, "G1 moves missing feed rate (F)")


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestDrillingOperation(unittest.TestCase):
    """Test creating Drilling operations."""

    def setUp(self):
        """Create a test document with job."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
        except ImportError:
            self.skipTest("Path.Main modules not available")

        # Create job
        placeholder = self.doc.addObject("Part::Box", "Placeholder")
        placeholder.Length = 100
        placeholder.Width = 100
        placeholder.Height = 10
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()

        self.job = PathJob.Create("TestJob", [placeholder])
        extent = App.Vector(100, 100, 10)
        # Stock from (0,0,-10) to (100,100,0) - top at Z=0
        placement = App.Placement(App.Vector(0, 0, -10), App.Rotation())
        self.job.Stock = PathStock.CreateBox(self.job, extent, placement)
        self.doc.recompute()

    def tearDown(self):
        """Clean up."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_create_drilling_operation(self):
        """Test creating a Drilling operation with parentJob."""
        try:
            from Path.Op.Drilling import Create as DrillingCreate
            from Path.Tool import Controller as PathToolController  # noqa: F401
        except ImportError:
            self.skipTest("Path.Op.Drilling not available")

        # Create TWO tool controllers to test PathUtils.findToolController bug fix
        tc1 = create_tool_controller(
            self.doc, self.job, "TC: 1/8 EM", 1, "endmill.fcstd", 3.175,
            spindle_speed=18000, horiz_feed=1000, vert_feed=300
        )

        tc2 = create_tool_controller(
            self.doc, self.job, "TC: 1/4 EM", 2, "endmill.fcstd", 6.35,
            spindle_speed=18000, horiz_feed=1500, vert_feed=500
        )

        self.job.Tools.Group = self.job.Tools.Group + [tc1, tc2]
        self.doc.recompute()

        # Create sketch with circles for drilling
        sketch = self.doc.addObject("Sketcher::SketchObject", "DrillSketch")
        # Add 3 circles at different positions
        import Part as PartModule
        sketch.addGeometry(PartModule.Circle(App.Vector(20, 20, 0), App.Vector(0, 0, 1), 3.0))
        sketch.addGeometry(PartModule.Circle(App.Vector(50, 50, 0), App.Vector(0, 0, 1), 3.0))
        sketch.addGeometry(PartModule.Circle(App.Vector(80, 80, 0), App.Vector(0, 0, 1), 3.0))
        self.doc.recompute()

        # Use the second TC (1/4") for this operation
        # Patch UserInput to avoid PathUtils.findToolController crash with 2+ TCs
        with patch_user_input_for_tc(tc2):
            drilling_op = DrillingCreate("TestDrilling", obj=None, parentJob=self.job)

        self.assertIsNotNone(drilling_op, "Drilling operation creation failed")

        # Set base with explicit edge names (circles are edges in sketch)
        drilling_op.Base = [(sketch, ("Edge1", "Edge2", "Edge3"))]

        # Clear expressions before setting depth values
        # Drilling ops have expressions on StartDepth, FinalDepth, and PeckDepth
        drilling_op.setExpression("StartDepth", None)
        drilling_op.setExpression("FinalDepth", None)
        drilling_op.setExpression("PeckDepth", None)

        # Set depth parameters
        # Stock top is Z=0, drill down to Z=-8
        drilling_op.StartDepth = 0.0  # Start at stock top
        drilling_op.FinalDepth = -8.0  # Drill 8mm deep (negative = below stock top)

        # Enable peck drilling
        drilling_op.PeckEnabled = True
        drilling_op.PeckDepth = 2.0  # 2mm peck depth

        drilling_op.ToolController = tc2  # Use the 1/4" endmill

        # Add to job explicitly via Proxy
        if hasattr(self.job, "Proxy") and hasattr(self.job.Proxy, "addOperation"):
            self.job.Proxy.addOperation(drilling_op, before=None)
        else:
            self.job.Operations.Group = self.job.Operations.Group + [drilling_op]

        self.doc.recompute()

        # DIAGNOSTIC: Print depth values after recompute
        print("\n[Drilling Op Diagnostics]")
        print(f"  ExpressionEngine: {drilling_op.ExpressionEngine}")
        print(f"  StartDepth: {drilling_op.StartDepth}")
        print(f"  FinalDepth: {drilling_op.FinalDepth}")
        print(f"  PeckEnabled: {drilling_op.PeckEnabled}")
        print(f"  PeckDepth: {drilling_op.PeckDepth}")
        print(f"  Path.Commands: {len(drilling_op.Path.Commands)}")
        if len(drilling_op.Path.Commands) > 0:
            print(f"  First 5 commands: {[(cmd.Name, cmd.Parameters) for cmd in drilling_op.Path.Commands[:5]]}")
            print(f"  Command types: {list(set(cmd.Name for cmd in drilling_op.Path.Commands))}")
            # Show Z values
            z_moves = [cmd.Parameters.get('Z') for cmd in drilling_op.Path.Commands if 'Z' in cmd.Parameters]
            if z_moves:
                print(f"  Z values: min={min(z_moves):.3f}, max={max(z_moves):.3f}")

        # Verify operation was added
        self.assertIn(drilling_op, self.job.Operations.Group)

        # Verify operation has path commands
        self.assertGreater(len(drilling_op.Path.Commands), 0, "Drilling has no path commands")

        # Verify depth parameters are correct after recompute
        self.assertAlmostEqual(drilling_op.StartDepth.Value, 0.0, places=2,
                               msg="StartDepth should be 0 (stock top)")
        self.assertAlmostEqual(drilling_op.FinalDepth.Value, -8.0, places=2,
                               msg="FinalDepth should be -8.0 (8mm below stock top)")

        # Verify peck drilling is enabled
        self.assertTrue(drilling_op.PeckEnabled, "PeckEnabled should be True")
        self.assertAlmostEqual(drilling_op.PeckDepth.Value, 2.0, places=2,
                               msg="PeckDepth should be 2.0mm")

        # CRITICAL: Post-process and verify G-code has no canned cycles
        # Drilling ops emit G81/G82/G83 which GRBL doesn't support
        # Post-processor MUST expand them to G0/G1 moves
        output_file = os.path.join(self.test_dir, "drilling_test.nc")

        # Load repo's post-processor directly (not installed version)
        repo_post_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "post", "freeshapeoko_grbl_post.py"
        )

        try:
            # Import the repo's post-processor module directly
            import importlib.util
            spec = importlib.util.spec_from_file_location("freeshapeoko_grbl_post", repo_post_path)
            post_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(post_module)

            print(f"\n[Post-processor loaded from: {repo_post_path}]")

            # Call export function directly
            # Pass TCs + operations (the Job itself has no Path), like the CAM exporter does
            post_objects = list(self.job.Tools.Group) + list(self.job.Operations.Group)
            post_data = post_module.export(
                post_objects,
                output_file,
                "--precision=4 --safe-z=10 --metric"
            )

            # post_data is list of (subpart, gcode) tuples
            if isinstance(post_data, list):
                with open(output_file, 'w', encoding="utf-8") as f:
                    for subpart, gcode in post_data:
                        f.write(gcode)
            else:
                # Fallback: write directly
                with open(output_file, 'w', encoding="utf-8") as f:
                    f.write(str(post_data))

            # Read posted G-code
            with open(output_file, 'r', encoding="utf-8") as f:
                gcode_content = f.read()

            print("\n[Drilling G-code Verification]")
            print(f"  Post loaded from: {repo_post_path}")
            print(f"  Output file: {output_file}")
            print(f"  G-code length: {len(gcode_content)} bytes")

            # Assert NO canned cycles (G81/G82/G83) - check actual commands, not comments
            # Strip comments before checking
            import re
            gcode_no_comments = re.sub(r';.*$', '', gcode_content, flags=re.MULTILINE)
            gcode_no_comments = re.sub(r'\([^)]*\)', '', gcode_no_comments)

            self.assertNotIn("G81", gcode_no_comments, "Posted G-code contains G81 (should be expanded)")
            self.assertNotIn("G82", gcode_no_comments, "Posted G-code contains G82 (should be expanded)")
            self.assertNotIn("G83", gcode_no_comments, "Posted G-code contains G83 (should be expanded)")

            # Assert HAS G1 moves to Z=-8 (or close to it)
            # Find all G1 Z moves with F (feed rate)
            g1_z_pattern = r'G1.*Z([-+]?\d+\.?\d*)'
            g1_z_moves = re.findall(g1_z_pattern, gcode_content)
            g1_z_values = [float(z) for z in g1_z_moves]

            # Find G1 moves with F parameter
            g1_with_f = re.findall(r'G1.*F\d+', gcode_content)

            print(f"  G1 Z moves found: {len(g1_z_values)}")
            if g1_z_values:
                print(f"  Z values: min={min(g1_z_values):.3f}, max={max(g1_z_values):.3f}")
            print(f"  G1 moves with F: {len(g1_with_f)}")

            # Should have G1 moves to around Z=-8 (drilling depth)
            self.assertGreater(len(g1_z_values), 0, "No G1 Z moves found in drilling G-code")

            # Check that at least one G1 move goes to depth (Z=-8 or very close)
            deep_moves = [z for z in g1_z_values if z < -7.5]  # Allow some tolerance
            self.assertGreater(len(deep_moves), 0,
                               f"No G1 moves to drilling depth (expected Z~=-8, found Z min={min(g1_z_values) if g1_z_values else 'none'})")

            # CRITICAL: Assert G1 moves have F (feed rate) - GRBL will error without it
            self.assertGreater(len(g1_with_f), 0,
                               "No G1 moves with F parameter - GRBL will error with undefined feed rate")

        except Exception as e:
            print(f"[Drilling G-code Verification] Error: {e}")
            import traceback
            traceback.print_exc()
            raise


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestVCarveOperation(unittest.TestCase):
    """Test creating V-carve operations."""

    def setUp(self):
        """Create a test document with job."""
        self.doc = App.newDocument("TestDoc")
        self.test_dir = tempfile.mkdtemp()

        try:
            from Path.Main import Job as PathJob
            from Path.Main import Stock as PathStock
        except ImportError:
            self.skipTest("Path.Main modules not available")

        # Create job
        placeholder = self.doc.addObject("Part::Box", "Placeholder")
        placeholder.Length = 100
        placeholder.Width = 100
        placeholder.Height = 10
        # Z ZERO CONVENTION: Stock top at Z=0, model from -height to 0
        placeholder.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()

        self.job = PathJob.Create("TestJob", [placeholder])
        extent = App.Vector(100, 100, 10)
        # Stock from (0,0,-10) to (100,100,0) - top at Z=0
        placement = App.Placement(App.Vector(0, 0, -10), App.Rotation())
        self.job.Stock = PathStock.CreateBox(self.job, extent, placement)
        self.doc.recompute()

    def tearDown(self):
        """Clean up."""
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_create_vcarve_operation(self):
        """Test creating a V-carve operation with parentJob."""
        try:
            from Path.Op.Vcarve import Create as VcarveCreate
            from Path.Tool import Controller as PathToolController  # noqa: F401
        except ImportError:
            self.skipTest("Path.Op.Vcarve not available")

        # Create TWO tool controllers to test PathUtils.findToolController bug fix
        tc1 = create_tool_controller(
            self.doc, self.job, "TC: 60° V-bit", 1, "v-bit.fcstd", 6.35,
            spindle_speed=18000, horiz_feed=1200, vert_feed=400,
            angle=60, tip_diameter=0.1
        )

        tc2 = create_tool_controller(
            self.doc, self.job, "TC: 90° V-bit", 2, "v-bit.fcstd", 6.35,
            spindle_speed=18000, horiz_feed=1200, vert_feed=400,
            angle=90, tip_diameter=0.1
        )

        self.job.Tools.Group = self.job.Tools.Group + [tc1, tc2]
        self.doc.recompute()

        # Create CLOSED sketch for V-carving (rectangle, like probe_vcarve.py)
        # Vcarve needs closed shapes; open edges give "no engraveable element"
        sketch = self.doc.addObject("Sketcher::SketchObject", "VCarveSketch")
        pts = [App.Vector(20, 20, 0), App.Vector(60, 20, 0),
               App.Vector(60, 50, 0), App.Vector(20, 50, 0)]
        for i in range(4):
            sketch.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]))
        self.doc.recompute()

        # Build Part::Feature face from closed sketch (REQUIRED for Vcarve)
        face_obj = self.doc.addObject("Part::Feature", "VCarveFace")
        face_obj.Shape = Part.Face(Part.Wire(sketch.Shape.Edges))
        self.doc.recompute()

        # Use the second TC (90° V-bit) for this operation
        # Patch UserInput to avoid PathUtils.findToolController crash with 2+ TCs
        with patch_user_input_for_tc(tc2):
            vcarve_op = VcarveCreate("TestVCarve", obj=None, parentJob=self.job)

        self.assertIsNotNone(vcarve_op, "V-carve operation creation failed")

        # Set base to Part::Feature face (REQUIRED, not sketch edges)
        vcarve_op.Base = [(face_obj, ("Face1",))]

        # Clear expressions before setting depth values
        vcarve_op.setExpression("StartDepth", None)
        vcarve_op.setExpression("FinalDepth", None)

        # Set depth parameters
        # Stock top is Z=0, max V-carve depth to Z=-3
        vcarve_op.StartDepth = 0.0  # Start at stock top
        vcarve_op.FinalDepth = -3.0  # Max V-carve depth 3mm (negative = below stock top)
        vcarve_op.ToolController = tc2  # Use the 90° V-bit

        # Add to job explicitly via Proxy
        if hasattr(self.job, "Proxy") and hasattr(self.job.Proxy, "addOperation"):
            self.job.Proxy.addOperation(vcarve_op, before=None)
        else:
            self.job.Operations.Group = self.job.Operations.Group + [vcarve_op]

        self.doc.recompute()

        # DIAGNOSTIC: Print depth values after recompute
        print("\n[V-Carve Op Diagnostics]")
        print(f"  ExpressionEngine: {vcarve_op.ExpressionEngine}")
        print(f"  StartDepth: {vcarve_op.StartDepth}")
        print(f"  FinalDepth: {vcarve_op.FinalDepth}")
        print(f"  Base: {vcarve_op.Base}")
        if hasattr(vcarve_op, "ToolController") and vcarve_op.ToolController:
            tc = vcarve_op.ToolController
            if hasattr(tc, "Tool") and tc.Tool:
                tool = tc.Tool
                print(f"  Tool shape: {tool.Shape if hasattr(tool, 'Shape') else 'unknown'}")
                print(f"  Tool diameter: {tool.Diameter if hasattr(tool, 'Diameter') else 'unknown'}")
                if hasattr(tool, "CuttingEdgeAngle"):
                    print(f"  Tool angle: {tool.CuttingEdgeAngle}")
        print(f"  Path.Commands: {len(vcarve_op.Path.Commands)}")
        if len(vcarve_op.Path.Commands) > 0:
            print(f"  First 5 commands: {[(cmd.Name, cmd.Parameters) for cmd in vcarve_op.Path.Commands[:5]]}")
            print(f"  Command types: {list(set(cmd.Name for cmd in vcarve_op.Path.Commands))}")
            # Show Z values
            z_moves = [cmd.Parameters.get('Z') for cmd in vcarve_op.Path.Commands if 'Z' in cmd.Parameters]
            if z_moves:
                print(f"  Z values: min={min(z_moves):.3f}, max={max(z_moves):.3f}")
            # Count G1 moves
            g1_count = sum(1 for cmd in vcarve_op.Path.Commands if cmd.Name in ['G1', 'G01'])
            print(f"  G1 moves: {g1_count}")

        # Verify operation was added
        self.assertIn(vcarve_op, self.job.Operations.Group)

        # Verify operation has path commands
        self.assertGreater(len(vcarve_op.Path.Commands), 0, "V-carve has no path commands")

        # Verify operation has G1 moves with negative Z (actual cutting)
        g1_commands = [cmd for cmd in vcarve_op.Path.Commands if cmd.Name in ['G1', 'G01']]
        self.assertGreater(len(g1_commands), 0, "V-carve has no G1 (feed) moves")

        # Check for negative Z in G1 moves (cutting below stock top)
        negative_z_moves = [cmd for cmd in g1_commands if 'Z' in cmd.Parameters and cmd.Parameters['Z'] < 0]
        self.assertGreater(len(negative_z_moves), 0,
                           "V-carve has no G1 moves with negative Z (no actual cutting)")

        # Verify depth parameters are correct after recompute
        self.assertAlmostEqual(vcarve_op.StartDepth.Value, 0.0, places=2,
                               msg="StartDepth should be 0 (stock top)")
        self.assertAlmostEqual(vcarve_op.FinalDepth.Value, -3.0, places=2,
                               msg="FinalDepth should be -3.0 (3mm max below stock top)")


class TestFeedsSpeeds(unittest.TestCase):
    """Material/router data-driven feeds and speeds (pure data + Job properties)."""

    T201 = {"part_number": "201", "type": "EndMill", "geometry": {"diameter": 6.35, "flutes": 3}}
    T102 = {"part_number": "102", "type": "EndMill", "geometry": {"diameter": 3.175, "flutes": 2}}

    def setUp(self):
        import feeds_speeds
        self.fs = feeds_speeds

    def test_hardwood_slower_than_softwood(self):
        for rid, _name in self.fs.list_routers():
            for tool in (self.T201, self.T102):
                sw = self.fs.recommend("softwood", rid, tool)
                hw = self.fs.recommend("hardwood", rid, tool)
                self.assertLess(hw["feed_mm_min"], sw["feed_mm_min"], (rid, tool["part_number"]))

    def test_carbide_create_values_on_compact_router(self):
        sw = self.fs.recommend("softwood", "carbide_compact_router", self.T201)
        self.assertEqual(sw["dial"], "3")
        self.assertEqual(sw["rpm"], 18250)
        self.assertAlmostEqual(sw["feed_mm_min"], 75 * 25.4, places=2)
        self.assertAlmostEqual(sw["depth_per_pass_mm"], 0.06 * 25.4, places=3)
        hw = self.fs.recommend("hardwood", "carbide_compact_router", self.T201)
        self.assertAlmostEqual(hw["feed_mm_min"], 60 * 25.4, places=2)
        self.assertAlmostEqual(hw["plunge_mm_min"], 12 * 25.4, places=2)
        self.assertAlmostEqual(hw["depth_per_pass_mm"], 0.04 * 25.4, places=3)
        mdf = self.fs.recommend("mdf", "carbide_compact_router", self.T201)
        self.assertEqual(mdf["feed_mm_min"], sw["feed_mm_min"])

    def test_vfd_has_no_dial_and_comment(self):
        r = self.fs.recommend("softwood", "vfd_65mm", self.T201)
        self.assertIsNone(r["dial"])
        self.assertEqual(r["rpm"], 18000)
        self.assertIsNone(self.fs.dial_comment("vfd_65mm", 18000))
        self.assertEqual(self.fs.dial_comment("carbide_compact_router", 18000),
                         "Set router dial to 3 ~ 18250 RPM")

    def test_fallback_for_unlisted_bit(self):
        vbit = {"part_number": "302", "type": "VBit", "geometry": {"diameter": 6.35, "flutes": 2}}
        r = self.fs.recommend("hardwood", "carbide_compact_router", vbit)
        self.assertTrue(r["derived"])
        self.assertGreater(r["feed_mm_min"], 0)
        self.assertLess(r["feed_mm_min"], self.fs.recommend("hardwood", "carbide_compact_router", self.T201)["feed_mm_min"])

    def test_feed_unit_conversion(self):
        class UM:
            def __init__(self, imperial): self.i = imperial
            def mm_to_display(self, v): return v / 25.4 if self.i else v
            def display_to_mm(self, v): return v * 25.4 if self.i else v
        um = UM(True)
        self.assertAlmostEqual(self.fs.feed_to_display(um, 1905.0), 75.0)
        self.assertAlmostEqual(self.fs.feed_from_display(um, 75.0), 1905.0)

    def test_tool_library_angles(self):
        import json
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "Resources", "tools", "carbide3d_tools.json")
        with open(path, encoding="utf-8") as f:
            tools = {t["part_number"]: t for t in json.load(f)["tools"]}
        self.assertEqual(tools["301"]["geometry"]["angle"], 90)
        self.assertEqual(tools["302"]["geometry"]["angle"], 60)
        self.assertEqual(tools["201"]["geometry"]["flutes"], 3)

    @unittest.skipUnless(FREECAD_AVAILABLE, "needs FreeCAD")
    def test_job_choice_properties(self):
        import Path.Main.Job as PathJob
        doc = App.newDocument("FSChoice")
        try:
            box = doc.addObject("Part::Box", "B")
            job = PathJob.Create("Job", [box])
            self.assertEqual(self.fs.get_job_choice(job)[0] in dict(self.fs.list_materials()), True)
            self.fs.set_job_choice(job, "hardwood", "makita_rt0701")
            self.assertEqual(job.FreeShapeokoMaterial, "hardwood")
            self.assertEqual(job.FreeShapeokoRouter, "makita_rt0701")
            self.assertEqual(self.fs.get_job_choice(job), ("hardwood", "makita_rt0701"))
            self.assertFalse(self.fs.apply_stock_color(job))  # headless: no ViewObject
        finally:
            App.closeDocument(doc.Name)


class TestContourOffset(unittest.TestCase):
    """Contour wizard Offset field -> Profile.OffsetExtra moves the path."""

    def setUp(self):
        from Path.Main import Job as PathJob
        from Path.Main import Stock as PathStock
        self.doc = App.newDocument("OffsetDoc")
        ph = self.doc.addObject("Part::Box", "Placeholder")
        ph.Length, ph.Width, ph.Height = 100, 100, 10
        ph.Placement.Base = App.Vector(0, 0, -10)
        self.doc.recompute()
        self.job = PathJob.Create("Job", [ph])
        self.job.Stock = PathStock.CreateBox(self.job, App.Vector(100, 100, 10),
                                             App.Placement(App.Vector(0, 0, -10), App.Rotation()))
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)

    def _profile_max_x(self, offset_mm):
        from Path.Op.Profile import Create as ProfileCreate
        tc = create_tool_controller(self.doc, self.job, "TC: 1/4 EM", 1, "endmill.fcstd", 6.35,
                                    spindle_speed=18000, horiz_feed=1500, vert_feed=500)
        self.job.Tools.Group = [tc]
        sk = self.doc.addObject("Sketcher::SketchObject", "Sq")
        pts = [App.Vector(30, 30, 0), App.Vector(70, 30, 0), App.Vector(70, 70, 0), App.Vector(30, 70, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        self.doc.recompute()
        with patch_user_input_for_tc(tc):
            op = ProfileCreate("Profile", obj=None, parentJob=self.job)
        op.Base = [(sk, ("Edge1", "Edge2", "Edge3", "Edge4"))]
        op.Side = "Outside"
        for p in ("StartDepth", "FinalDepth", "StepDown"):
            op.setExpression(p, None)
        op.StartDepth, op.FinalDepth, op.StepDown = 0.0, -3.0, 3.0
        op.OffsetExtra = offset_mm  # what the wizard's Offset field sets
        op.ToolController = tc
        self.job.Proxy.addOperation(op, before=None)
        self.doc.recompute()
        self.assertAlmostEqual(op.OffsetExtra.Value, offset_mm, places=4)
        xs = [c.Parameters["X"] for c in op.Path.Commands if c.Name in ("G1", "G2", "G3") and "X" in c.Parameters]
        self.assertTrue(xs, "profile produced no cutting moves")
        return max(xs)

    def test_offset_extra_moves_path(self):
        base = self._profile_max_x(0.0)
        self.assertAlmostEqual(base, 70 + 3.175, places=2)
        out = self._profile_max_x(2.0)
        self.assertAlmostEqual(out - base, 2.0, places=2)
        inner = self._profile_max_x(-1.0)
        self.assertAlmostEqual(base - inner, 1.0, places=2)

    def test_wizard_sets_offset_extra(self):
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        src = open(os.path.join(root, "commands", "contour_wizard.py"), encoding="utf-8").read()
        cam = open(os.path.join(root, "cam_ops.py"), encoding="utf-8").read()
        self.assertIn('offset_mm=settings.get("offset_mm") or 0.0', src)
        self.assertIn("op.OffsetExtra = float(offset_mm or 0.0)", cam)
        self.assertIsNotNone(re.search(r'"offset_mm": self\.units_manager\.display_to_mm\(self\.offset_spin\.value\(\)\)', src))


def _post_gcode(job, test_dir):
    from Path.Post.Processor import PostProcessorFactory
    job.PostProcessor = "freeshapeoko_grbl"
    job.PostProcessorArgs = "--precision=4 --safe-z=10 --metric"
    job.PostProcessorOutputFile = os.path.join(test_dir, "out.nc")
    data = PostProcessorFactory.get_post_processor(job, job.PostProcessor).export()
    return "".join(g for _sp, g in data)


def _cut_points(op):
    pts, x, y, z = [], None, None, None
    for c in op.Path.Commands:
        x = c.Parameters.get("X", x)
        y = c.Parameters.get("Y", y)
        z = c.Parameters.get("Z", z)
        if c.Name in ("G1", "G2", "G3") and None not in (x, y, z):
            pts.append((x, y, z))
    return pts


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestAdvancedOps(unittest.TestCase):
    """Adaptive clearing, rest pass, flat-bottom V-carve, text, 3D rough and finish (cam_ops)."""

    def setUp(self):
        from Path.Main import Job as PathJob
        from Path.Main import Stock as PathStock
        import cam_ops
        self.cam = cam_ops
        self.test_dir = tempfile.mkdtemp()
        self.doc = App.newDocument("AdvDoc")
        App.setActiveDocument(self.doc.Name)
        ph = self.doc.addObject("Part::Box", "StockPlaceholder")
        ph.Length, ph.Width, ph.Height = 100, 100, 20
        ph.Placement.Base = App.Vector(0, 0, -20)
        self.doc.recompute()
        self.job = PathJob.Create("Job", [ph])
        self.doc.removeObject(self.job.Stock.Name)
        self.job.Stock = PathStock.CreateBox(self.job, App.Vector(100, 100, 20),
                                             App.Placement(App.Vector(0, 0, -20), App.Rotation()))
        for tc in list(self.job.Tools.Group):
            self.job.Tools.Group = [t for t in self.job.Tools.Group if t != tc]
            self.doc.removeObject(tc.Name)
        import feeds_speeds
        feeds_speeds.set_job_choice(self.job, "hardwood", "carbide_compact_router")
        self.doc.recompute()

    def tearDown(self):
        App.closeDocument(self.doc.Name)
        shutil.rmtree(self.test_dir, ignore_errors=True)

    def _square_sketch(self, a=30, b=70):
        sk = self.doc.addObject("Sketcher::SketchObject", "Sq")
        pts = [App.Vector(a, a, 0), App.Vector(b, a, 0), App.Vector(b, b, 0), App.Vector(a, b, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        self.doc.recompute()
        return sk

    def test_adaptive_clearing_and_rest_pass(self):
        cam = self.cam
        area = cam.face_feature(self.doc, cam.faces_from_objects([self._square_sketch()]))
        rough, rec = cam.create_adaptive_clearing(self.job, area, cam.find_tool("201"), 6.0,
                                                  stepdown_mm=2.0, stock_to_leave_mm=0.5)
        self.assertGreater(len(rough.Path.Commands), 10)
        self.assertAlmostEqual(rough.StockToLeave.Value, 0.5, places=3)
        self.assertAlmostEqual(min(p[2] for p in _cut_points(rough)), -6.0, places=2)
        # stock to leave keeps the 1/4" bit 0.5 mm off the 40 mm wall
        self.assertLessEqual(max(p[0] for p in _cut_points(rough)), 70 - 3.175 - 0.5 + 0.01)
        rest, _ = cam.create_rest_pass(self.job, area, cam.find_tool("102"), 6.0, stepdown_mm=1.0,
                                       rough_tool=cam.find_tool("201"), rough_stock_to_leave_mm=0.5)
        self.assertGreater(len(rest.Path.Commands), 10)
        rest_pts = _cut_points(rest)
        self.assertGreater(max(p[0] for p in rest_pts), 70 - 3.175 - 0.5)
        # true rest machining: the 1/8" bit stays in the band the 1/4" bit left along the walls
        # (0.5 leave + two small-bit diameters = 6.85 mm), never re-clears the middle
        inner = [p for p in rest_pts if 38 < p[0] < 62 and 38 < p[1] < 62]
        self.assertEqual(inner, [])
        nums = sorted(tc.ToolNumber for tc in self.job.Tools.Group)
        self.assertEqual(len(nums), len(set(nums)))
        self.assertAlmostEqual(rough.ToolController.SpindleSpeed, rec["rpm"])
        gcode = _post_gcode(self.job, self.test_dir)
        self.assertIn("G1", gcode)
        self.assertNotRegex(gcode, r"G8[0-9]")
        self.assertIn("(Set router dial to", gcode)

    def test_prune_invalid_operations(self):
        cam = self.cam
        area = cam.face_feature(self.doc, cam.faces_from_objects([self._square_sketch()]))
        vop, _ = cam.create_vcarve(self.job, area, cam.find_tool("301"), 2.0)
        self.assertTrue(cam.operation_is_usable(vop))

        class _Nameless:
            Name = None
            Document = None
            ToolController = None
        self.assertFalse(cam.operation_is_usable(_Nameless()))
        # A leftover Part object in Operations has a name but no tool controller (and a
        # deleted object is already dropped from Group; its Name raises ReferenceError).
        ghost = self.doc.addObject("Part::Box", "GhostOp")
        self.job.Operations.Group = list(self.job.Operations.Group) + [ghost]
        dropped = cam.prune_invalid_operations(self.job)
        self.assertEqual(dropped, 1)
        names = [op.Name for op in self.job.Operations.Group]
        self.assertTrue(all(names))
        self.assertIn(vop.Name, names)
        self.assertTrue(all(cam.operation_is_usable(op) for op in self.job.Operations.Group))

    def test_flat_bottom_vcarve(self):
        cam = self.cam
        vop, pocket, _area = cam.create_flat_bottom_vcarve(
            self.job, [self._square_sketch(20, 80)], cam.find_tool("301"), cam.find_tool("102"), 3.0)
        self.assertGreater(len(vop.Path.Commands), 0)
        self.assertIsNotNone(pocket)
        self.assertGreater(len(pocket.Path.Commands), 0)
        self.assertEqual(type(vop.Proxy).__name__, "ObjectCustom")      # contour passes, not medial axis
        wall = _cut_points(vop)
        self.assertAlmostEqual(min(p[2] for p in wall), -3.0, places=3)
        self.assertAlmostEqual(min(p[2] for p in _cut_points(pocket)), -3.0, places=2)
        inset = cam.flat_bottom_inset(3.0, cam.find_tool("301"))
        self.assertAlmostEqual(inset, 3.0, places=4)  # 90 deg bit: inset == depth
        tip_r = cam.find_tool("301")["geometry"].get("tip_diameter", 0.1) / 2.0
        self.assertLessEqual(max(p[0] for p in _cut_points(pocket)), 80 - inset + 0.01)
        # walls: at Z=-d the tip rides the outline inset by d*tan(45 deg)+tip radius (square, so
        # distance to the outline is just the smaller of the four gaps) and never goes deeper in
        for x, y, z in wall:
            gap = min(x - 20, 80 - x, y - 20, 80 - y)
            self.assertAlmostEqual(gap, -z * 1.0 + tip_r, places=2)
            self.assertLessEqual(gap, inset + tip_r + 0.01)
        # the deepest pass sits on the max-depth inset, so the wall meets the floor edge
        deepest = [p for p in wall if p[2] < -2.99]
        self.assertTrue(all(abs(min(x - 20, 80 - x, y - 20, 80 - y) - (inset + tip_r)) < 0.01
                            for x, y, _z in deepest))
        names = [op.Name for op in self.job.Operations.Group]
        self.assertLess(names.index(pocket.Name), names.index(vop.Name))   # floor first, then walls
        gcode = _post_gcode(self.job, self.test_dir)
        self.assertIn("G1", gcode)
        self.assertNotRegex(gcode, r"G8[0-9]")

    def test_flat_bottom_vcarve_circle_has_no_spokes(self):
        """Walls follow the outline: each pass is one constant-radius loop, plunges only at the
        loop start (no radial medial-axis moves)."""
        cam = self.cam
        sk = self.doc.addObject("Sketcher::SketchObject", "Circ")
        sk.addGeometry(Part.Circle(App.Vector(50, 50, 0), App.Vector(0, 0, 1), 30))
        self.doc.recompute()
        vop, pocket, _a = cam.create_flat_bottom_vcarve(
            self.job, [sk], cam.find_tool("301"), cam.find_tool("102"), 3.0, wall_stepdown_mm=1.0)
        self.assertIsNotNone(pocket)
        tip_r = cam.find_tool("301")["geometry"].get("tip_diameter", 0.1) / 2.0
        by_z = {}
        for x, y, z in _cut_points(vop):
            by_z.setdefault(round(z, 3), []).append(math.hypot(x - 50, y - 50))
        self.assertEqual(sorted(by_z), [-3.0, -2.0, -1.0])
        for z, radii in by_z.items():
            expect = 30 - (-z) - tip_r
            self.assertLess(max(radii) - min(radii), 0.02)              # constant radius: no radial moves
            self.assertAlmostEqual(sum(radii) / len(radii), expect, places=2)
        # smooth: small steps, and the only Z-only moves are the plunges (one per pass)
        pts = _cut_points(vop)
        steps = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]) if a[2] == b[2]]
        self.assertLess(max(steps), 2.5)
        plunges = [c for c in vop.Path.Commands if c.Name == "G1" and set(c.Parameters) <= {"Z", "F"}]
        self.assertEqual(len(plunges), 3)
        self.assertNotRegex(_post_gcode(self.job, self.test_dir), r"G8[0-9]")

    def test_flat_bottom_vcarve_clamps_to_bit_reach(self):
        cam = self.cam
        vbit = cam.find_tool("302")                       # 60 deg: reach = (r - tip_r) / tan(30)
        _t, _r, reach = cam.vbit_limits(vbit)
        vop, pocket, _a = cam.create_flat_bottom_vcarve(
            self.job, [self._square_sketch(10, 90)], vbit, cam.find_tool("102"), reach + 3.0)
        self.assertAlmostEqual(min(p[2] for p in _cut_points(vop)), -reach, places=2)

    def test_text_for_vcarve(self):
        cam = self.cam
        if not cam.default_font():
            self.skipTest("no system font")
        ss = cam.make_text(self.doc, "HI", 20.0, x=10, y=10)
        self.assertGreater(len(ss.Shape.Faces), 0)
        self.assertAlmostEqual(ss.Shape.BoundBox.ZMax, 0.0, places=4)
        area = cam.face_feature(self.doc, cam.faces_from_objects([ss]), "TextArea")
        vop, _ = cam.create_vcarve(self.job, area, cam.find_tool("302"), 3.0)
        self.assertGreater(len(vop.Path.Commands), 0)

    def test_installed_font_scan(self):
        """scan_installed_fonts returns labeled entries whose files still exist."""
        import fonts
        fonts.clear_font_cache()
        entries = fonts.scan_installed_fonts()
        self.assertGreater(len(entries), 0)
        for face in entries:
            self.assertTrue(os.path.isfile(face["path"]), face)
            self.assertTrue(face.get("label"))
            self.assertTrue(face.get("family"))
            if face["path"].lower().endswith(".ttc"):
                self.assertEqual(int(face.get("face_index") or 0), 0)
            self.assertFalse((face.get("label") or "").startswith("."))
            self.assertFalse((face.get("family") or "").startswith("."))
        path = fonts.default_font_path()
        self.assertTrue(path and os.path.isfile(path), path)
        arial_bold = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
        last = fonts.last_font_file()
        if last and os.path.isfile(last):
            self.assertEqual(os.path.realpath(path), os.path.realpath(last))
        elif os.path.isfile(arial_bold):
            self.assertEqual(os.path.realpath(path), os.path.realpath(arial_bold))

    def test_font_name_table_reader(self):
        """Pure-Python name table reader agrees with fontTools on Arial Bold."""
        import fonts
        path = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"
        if not os.path.isfile(path):
            entries = fonts.scan_installed_fonts()
            if not entries:
                self.skipTest("no system font")
            path = entries[0]["path"]
        pure = fonts.faces_pure(path)
        self.assertGreater(len(pure), 0)
        self.assertTrue(pure[0].get("family"))
        if os.path.basename(path).lower().startswith("arial bold"):
            self.assertEqual(pure[0]["family"].lower(), "arial")
            self.assertEqual(pure[0]["style"].lower(), "bold")
        try:
            import fontTools  # noqa: F401
        except ImportError:
            return
        ft = fonts.faces_fonttools(path)
        self.assertEqual(ft[0]["family"].lower(), pure[0]["family"].lower())
        self.assertEqual(ft[0]["style"].lower(), pure[0]["style"].lower())

    def test_shapestring_from_scanned_font(self):
        """Draft ShapeString is created from a font returned by the system scan."""
        import fonts
        entries = fonts.scan_installed_fonts()
        if not entries:
            self.skipTest("no system font")
        entry = None
        for face in entries:
            if fonts._is_arial_bold(face):
                entry = face
                break
        if entry is None:
            entry = entries[0]
        ss = self.cam.make_text(self.doc, "HI", 20.0, font_file=entry["path"], x=10, y=10)
        self.assertGreater(len(ss.Shape.Faces), 0)
        self.assertEqual(os.path.realpath(ss.FontFile), os.path.realpath(entry["path"]))
        self.assertAlmostEqual(ss.Shape.BoundBox.ZMax, 0.0, places=4)

    def test_ttc_only_first_face_is_usable(self):
        """ShapeString accepts .ttc but has no face index; later faces are omitted."""
        import fonts
        preferred = [
            "/System/Library/Fonts/Helvetica.ttc",
            "/System/Library/Fonts/Courier.ttc",
            "/System/Library/Fonts/LucidaGrande.ttc",
        ]
        ttc = None
        for path in preferred:
            if os.path.isfile(path):
                ttc = path
                break
        if ttc is None:
            for path, ext in fonts.iter_font_files():
                lower = path.lower()
                if ext == ".ttc" and "emoji" not in lower and "color" not in lower:
                    ttc = path
                    break
        if not ttc:
            self.skipTest("no .ttc font on this system")
        all_faces = fonts.faces_in_file(ttc)
        if len(all_faces) < 2:
            self.skipTest("ttc has only one face")
        usable = [f for f in fonts.scan_installed_fonts()
                  if os.path.realpath(f["path"]) == os.path.realpath(ttc)]
        self.assertEqual(len(usable), 1)
        self.assertEqual(int(usable[0].get("face_index") or 0), 0)
        ss = self.cam.make_text(self.doc, "A", 15.0, font_file=ttc, x=0, y=0)
        self.assertGreater(len(ss.Shape.Wires) + len(ss.Shape.Faces), 0)

    def test_text_toolpath_modes(self):
        """Each Add Text toolpath mode (V-carve, flat-bottom V-carve, pocket) yields a path."""
        cam = self.cam
        if not cam.default_font():
            self.skipTest("no system font")
        vbit = cam.find_tool("301")
        flat = cam.find_tool("102")
        modes = (
            ("vcarve", dict(vbit=vbit, depth_mm=2.0)),
            ("flat_vcarve", dict(vbit=vbit, flat_tool=flat, depth_mm=2.0,
                                 stepdown_mm=1.0, wall_stepdown_mm=1.0)),
            ("pocket", dict(flat_tool=flat, depth_mm=2.0, stepdown_mm=1.0)),
        )
        for i, (mode, kwargs) in enumerate(modes):
            ss = cam.make_text(self.doc, "HO", 30.0, x=5.0, y=5.0 + 40 * i)
            ops = cam.create_text_toolpath(self.job, ss, mode, **kwargs)
            usable = [op for op in ops if op is not None]
            self.assertTrue(usable, "mode %s created no operations" % mode)
            for op in usable:
                self.assertTrue(cam.operation_is_usable(op), op)
                self.assertGreater(len(op.Path.Commands), 0, "%s %s" % (mode, op.Label))
            cam.prune_invalid_operations(self.job)
            self.doc.recompute()

    def _dome(self):
        dome = Part.makeBox(100, 100, 6, App.Vector(0, 0, -20)).fuse(
            Part.makeSphere(25, App.Vector(50, 50, -30)).common(
                Part.makeBox(100, 100, 14, App.Vector(0, 0, -14)))).removeSplitter()
        obj = self.doc.addObject("Part::Feature", "Dome")
        obj.Shape = dome
        self.doc.recompute()
        models = self.cam.prepare_3d_model(self.job, obj)
        self.assertEqual([m.Name for m in models], ["Dome"])  # placeholder removed
        return obj

    def test_3d_rough(self):
        cam = self.cam
        self._dome()
        op, _ = cam.create_3d_rough(self.job, cam.find_tool("201"), stepdown_mm=3.0, stepover_pct=40,
                                    stock_to_leave_mm=0.5)
        pts = _cut_points(op)
        self.assertGreater(len(pts), 50)
        self.assertLess(min(p[2] for p in pts), -10)
        # never below the dome top (-5) near its centre
        centre = [p for p in pts if (p[0] - 50) ** 2 + (p[1] - 50) ** 2 < 25]
        self.assertTrue(all(p[2] >= -5.0 for p in centre), min([p[2] for p in centre] or [0]))
        self.assertIn("G1", _post_gcode(self.job, self.test_dir))

    def test_3d_rough_defaults_keep_move_count_low(self):
        """Default step-down is deeper than the full-slot DOC and Tolerance is 0.2 mm: a typical
        part must stay far below the 169k moves seen with 1 mm layers / 0.1 mm tolerance."""
        cam = self.cam
        self._dome()
        tool = cam.find_tool("201")
        rec = cam.rec_for(self.job, tool)
        sd = cam.rough_stepdown(tool, rec)
        self.assertGreater(sd, rec["depth_per_pass_mm"])
        self.assertLessEqual(sd, tool["geometry"]["diameter"] / 2.0 + 1e-6)
        op, _ = cam.create_3d_rough(self.job, tool)           # all defaults
        self.assertAlmostEqual(op.Tolerance, 0.2, places=3)
        self.assertAlmostEqual(op.StepDown.Value, sd, places=2)
        self.assertEqual(op.StepOver, int(round(rec["stepover_pct"])))
        self.assertGreater(len(op.Path.Commands), 50)
        self.assertLess(len(op.Path.Commands), 50000)

    def _ocl_finish(self, method):
        cam = self.cam
        if not cam.ocl_available():
            self.skipTest("OpenCamLib not installed")
        self._dome()
        op, _ = cam.create_3d_finish(self.job, cam.find_tool("101"), stepdown_mm=1.0, stepover_pct=15,
                                     method=method, sample_interval_mm=1.0)
        self.assertEqual(op.Proxy.__class__.__name__, {"surface": "ObjectSurface",
                                                       "waterline": "ObjectWaterline"}[method])
        pts = _cut_points(op)
        self.assertGreater(len(pts), 20)
        zs = [p[2] for p in pts]
        self.assertGreaterEqual(min(zs), -14.0 - 0.01)      # never into the base plate
        self.assertGreaterEqual(max(zs), -6.5)              # reaches up near the dome top (-5)
        centre = [p for p in pts if (p[0] - 50) ** 2 + (p[1] - 50) ** 2 < 4]  # sphere is -5.08 at r=2
        self.assertTrue(all(p[2] >= -5.1 for p in centre))
        self.assertIn("G1", _post_gcode(self.job, self.test_dir))

    def test_3d_finish_surface_ocl(self):
        self._ocl_finish("surface")

    def test_3d_finish_waterline_ocl(self):
        self._ocl_finish("waterline")

    def test_finish_quality_presets(self):
        cam = self.cam
        self.assertAlmostEqual(cam.scallop_height(6.35, 10), 3.175 - (3.175 ** 2 - 0.3175 ** 2) ** 0.5, 6)
        self.assertLess(cam.scallop_height(6.35, 5), cam.scallop_height(6.35, 10))
        self.assertLess(cam.scallop_height(6.35, 10), cam.scallop_height(6.35, 20))
        self._dome()
        if cam.ocl_available():
            for q, so, si in (("draft", 20, 1.0), ("fine", 5, 0.25)):
                op, _ = cam.create_3d_finish(self.job, cam.find_tool("101"), stepover_pct=33,
                                             sample_interval_mm=2.0, quality=q, name="F_" + q)
                self.assertAlmostEqual(float(op.StepOver), so)
                self.assertAlmostEqual(op.SampleInterval.Value, si)
        op, _ = cam.create_3d_finish(self.job, cam.find_tool("101"), quality="draft", force_fallback=True,
                                     name="F_fallback")
        self.assertAlmostEqual(op.StepDown.Value, 1.0)

    def test_3d_rough_raster(self):
        cam = self.cam
        if not cam.ocl_available():
            self.skipTest("OpenCamLib not installed")
        self._dome()
        op, _ = cam.create_3d_rough(self.job, cam.find_tool("201"), stepdown_mm=3.0, stepover_pct=40,
                                    stock_to_leave_mm=0.5, strategy="raster")
        self.assertEqual(op.Proxy.__class__.__name__, "ObjectSurface")
        self.assertEqual(op.LayerMode, "Multi-pass")
        pts = _cut_points(op)
        self.assertGreater(len(pts), 50)
        zs = [p[2] for p in pts]
        self.assertGreaterEqual(min(zs), -14.0 + 0.5 - 0.01)      # leaves 0.5 over the base plate
        self.assertTrue(any(abs(z + 3.0) < 1e-6 for z in zs))   # first 3 mm layer clears stock above the dome
        centre = [p for p in pts if (p[0] - 50) ** 2 + (p[1] - 50) ** 2 < 16]
        self.assertTrue(centre and all(p[2] >= -5.0 + 0.5 - 0.35 for p in centre), centre[:5])
        self.assertIn("G1", _post_gcode(self.job, self.test_dir))

    def test_undercut_detection(self):
        cam = self.cam
        dome = Part.makeBox(100, 100, 6, App.Vector(0, 0, -20)).fuse(
            Part.makeSphere(25, App.Vector(50, 50, -30)).common(
                Part.makeBox(100, 100, 14, App.Vector(0, 0, -14)))).removeSplitter()
        self.assertEqual(cam.find_undercuts([dome]), [])
        self.assertEqual(cam.undercut_warning([dome]), "")
        self.assertEqual(cam.find_undercuts([Part.makeBox(10, 10, 10)]), [])
        # mushroom: 20x20 stem with a 60x60 cap on top -> the cap's underside is an undercut
        mush = Part.makeBox(20, 20, 10, App.Vector(20, 20, 0)).fuse(
            Part.makeBox(60, 60, 5, App.Vector(0, 0, 10))).removeSplitter()
        found = cam.find_undercuts([mush])
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0]["area"], 3600 - 400, 1)
        self.assertAlmostEqual(found[0]["z"], 10.0, 3)
        # an overhanging ball (lower hemisphere faces down)
        ball = Part.makeBox(40, 40, 5).fuse(Part.makeSphere(8, App.Vector(20, 20, 15))).fuse(
            Part.makeCylinder(2, 10, App.Vector(20, 20, 5))).removeSplitter()
        self.assertTrue(cam.find_undercuts([ball]))
        self.assertIn("Undercut warning", cam.undercut_warning([mush]))

    def test_3d_finish(self):
        cam = self.cam
        self._dome()
        op, _ = cam.create_3d_finish(self.job, cam.find_tool("101"), stepdown_mm=1.0, stepover_pct=10,
                                     force_fallback=True)
        pts = _cut_points(op)
        self.assertGreater(len(pts), 20)
        centre = [p for p in pts if (p[0] - 50) ** 2 + (p[1] - 50) ** 2 < 4]
        self.assertTrue(all(p[2] >= -5.0 for p in centre))
        self.assertIn("G1", _post_gcode(self.job, self.test_dir))

    def _chamfer_xy(self, op):
        import re as _re
        pts = [(float(m.group(1)), float(m.group(2))) for l in op.Gcode
               for m in [_re.match(r"G1 X(-?[\d.]+) Y(-?[\d.]+)", l)] if m]
        zs = [float(l.split("Z")[1].split()[0]) for l in op.Gcode if l.startswith("G1 Z")]
        return pts, zs

    def test_chamfer_outside_inside_passes(self):
        import simulation as sim
        cam = self.cam
        vbit = cam.find_tool("301")                     # 90 deg, 0.25 mm tip
        op, used = cam.create_chamfer(self.job, [self._square_sketch(30, 70)], vbit, 2.0, "Outside")
        self.doc.recompute()
        pts, zs = self._chamfer_xy(op)
        top = self.job.Stock.Shape.BoundBox.ZMax
        self.assertAlmostEqual(used, 2.0, places=3)
        self.assertAlmostEqual(min(x for x, _ in pts), 29.875, places=2)   # tip flat just outside the edge
        self.assertAlmostEqual(max(x for x, _ in pts), 70.125, places=2)
        self.assertEqual([round(top - z, 3) for z in zs], [2.0])          # 2 mm wide on a 90 deg bit
        inside, _ = cam.create_chamfer(self.job, [self._square_sketch(30, 70)], vbit, 2.5, "Inside",
                                       stepdown_mm=1.0, name="ChamferIn")
        self.doc.recompute()
        pts, zs = self._chamfer_xy(inside)
        self.assertAlmostEqual(min(x for x, _ in pts), 30.125, places=2)
        self.assertEqual([round(top - z, 3) for z in zs], [0.833, 1.667, 2.5])
        # too wide for the cone: clamped to what it reaches
        _op, used = cam.create_chamfer(self.job, [self._square_sketch(30, 70)], vbit, 10.0, name="Wide")
        self.assertAlmostEqual(used, 3.175 - 0.125, places=2)
        # chamfer mill, simulated and posted like any op
        mill, _ = cam.create_chamfer(self.job, [self._square_sketch(10, 90)], cam.find_tool("601"), 1.0,
                                     name="Mill")
        self.doc.recompute()
        self.assertIn("Chamfer", mill.ToolController.Tool.Label + mill.ToolController.Label)
        labels = [tp.label for tp in sim.from_job(self.job, corner=None, load=None).toolpaths]
        for name in ("Chamfer", "ChamferIn", "Mill"):
            self.assertIn(name, labels)
        with self.assertRaises(RuntimeError):
            cam.create_chamfer(self.job, [], vbit, 1.0)

    def test_texture_toolpath(self):
        import re as _re
        import random
        import simulation as sim
        cam = self.cam
        ball = cam.find_tool("101")                   # 1/8" ball
        op, n = cam.create_texture(self.job, [self._square_sketch(30, 70)], ball, depth_mm=1.0, spacing_mm=3.0,
                                   stroke_mm=8.0, randomness=0.5, angle_deg=0.0, seed=7)
        self.doc.recompute()
        top = self.job.Stock.Shape.BoundBox.ZMax
        pts = [tuple(float(v) for v in m.groups()) for l in op.Gcode
               for m in [_re.match(r"G1 X(-?[\d.]+) Y(-?[\d.]+) Z(-?[\d.]+)", l)] if m]
        self.assertGreater(n, 20)
        r = 3.175 / 2
        self.assertGreaterEqual(min(p[0] for p in pts), 30 + r - 1e-3)   # bit stays inside the outline
        self.assertLessEqual(max(p[1] for p in pts), 70 - r + 1e-3)
        self.assertGreaterEqual(min(p[2] for p in pts), top - 1.0 - 1e-6)
        self.assertLess(min(p[2] for p in pts), top - 0.9)
        rows = sorted({round(p[1], 3) for p in pts})
        self.assertTrue(10 <= len(rows) <= 14, rows)                      # ~ (40 - 2r) / 3 rows
        # same seed -> same pattern; another seed -> another one
        op2, _ = cam.create_texture(self.job, [self._square_sketch(30, 70)], ball, 1.0, 3.0, 8.0, 0.5, 0.0, 7,
                                    name="Texture2")
        op3, _ = cam.create_texture(self.job, [self._square_sketch(30, 70)], ball, 1.0, 3.0, 8.0, 0.5, 0.0, 8,
                                    name="Texture3")
        self.assertEqual(list(op2.Gcode), list(op.Gcode))
        self.assertNotEqual(list(op3.Gcode), list(op.Gcode))
        # regular, rotated 90 deg: rows run along Y
        op4, _ = cam.create_texture(self.job, [self._square_sketch(30, 70)], ball, 0.5, 4.0, 10.0, 0.0, 90.0, 1,
                                    name="Texture4")
        p4 = [tuple(float(v) for v in m.groups()) for l in op4.Gcode
              for m in [_re.match(r"G1 X(-?[\d.]+) Y(-?[\d.]+) Z(-?[\d.]+)", l)] if m]
        self.assertLessEqual(len({round(p[0], 3) for p in p4}), 10)
        self.doc.recompute()
        labels = [tp.label for tp in sim.from_job(self.job, corner=None, load=None).toolpaths]
        self.assertIn("Texture", labels)
        strokes = cam.texture_strokes([(0.0, 100.0, 0.0)], 1.0, 10.0, 0.0, random.Random(1))
        self.assertEqual(len(strokes), 9)                                  # 10 mm + 1.5 mm gap, regular
        self.assertTrue(all(abs(b - a - 10.0) < 1e-9 and d == 1.0 for a, b, _v, d in strokes[:8]))
        self.assertAlmostEqual(strokes[-1][1], 100.0)                      # the last one is shortened to fit
        with self.assertRaises(RuntimeError):
            cam.create_texture(self.job, [self._square_sketch(30, 31)], cam.find_tool("202"), name="TooSmall")


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestRelief(unittest.TestCase):
    """3D Relief: dome / taper / flat / ramp height fields -> solid in the stock -> 3D ops."""

    setUp = TestAdvancedOps.setUp
    tearDown = TestAdvancedOps.tearDown

    def _obj(self, shape, name="Shape"):
        o = self.doc.addObject("Part::Feature", name)
        o.Shape = shape
        return o

    def _circle(self, r=25, c=(50, 50)):
        return self._obj(Part.Face(Part.Wire(Part.makeCircle(r, App.Vector(c[0], c[1], 0)))), "Circle")

    def _rect(self, x0=30, y0=40, x1=70, y1=60):
        pts = [App.Vector(x, y, 0) for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]
        return self._obj(Part.Face(Part.makePolygon(pts)), "Rect")

    def _field(self, objs, **kw):
        import relief
        faces = self.cam.faces_from_objects(objs)
        kw.setdefault("cell", 1.0)
        return relief.compute_relief(self.job, faces, **kw)

    def test_dome_peak_and_monotonic(self):
        xs, ys, Z, info = self._field([self._circle()], kind="dome", height=10.0)
        self.assertAlmostEqual(info["peak_height"], 10.0, 6)
        self.assertAlmostEqual(float(Z.max()), 0.0, 6)               # top at the stock top (Z0)
        self.assertAlmostEqual(info["background_z"], -10.0, 6)
        j = int(abs(ys - 50.0).argmin())
        i0 = int(abs(xs - 50.0).argmin())
        self.assertAlmostEqual(float(xs[i0]), 50.0, 6)               # a grid line through the peak
        row = Z[i0:, j]
        self.assertTrue((row[1:] <= row[:-1] + 1e-9).all())          # falls monotonically outward
        self.assertAlmostEqual(float(row[0]), 0.0, 6)
        self.assertAlmostEqual(float(row[-1]), -10.0, 6)             # background level
        # circular-ish profile: at half the radius the height is h*sqrt(1-(1-0.5)^2) = 8.66
        k = int(abs(xs - 62.5).argmin())
        d = 25.0 - abs(float(xs[k]) - 50.0)
        self.assertAlmostEqual(float(Z[k, j]) + 10.0, 10.0 * (1 - (1 - d / 25.0) ** 2) ** 0.5, 2)

    def test_dome_by_angle(self):
        import math
        xs, ys, Z, info = self._field([self._circle()], kind="dome", dome_by="angle", angle=45.0)
        expect = 25.0 / math.sin(math.radians(45)) * (1 - math.cos(math.radians(45)))
        self.assertAlmostEqual(info["peak_height"], expect, delta=0.01)
        xs2, ys2, Z2, info2 = self._field([self._circle()], kind="dome", dome_by="angle", angle=90.0)
        self.assertAlmostEqual(info2["peak_height"], 25.0, delta=0.03)        # hemisphere

    def test_taper_ridge_height(self):
        import math
        r = self._rect()                                             # 40 x 20: ridge along y = 50
        xs, ys, Z, info = self._field([r], kind="taper", angle=30.0, top_at_stock=False, start=-20.0,
                                      limit_to_stock=False)
        self.assertAlmostEqual(info["peak_height"], 10.0 * math.tan(math.radians(30)), 6)
        rel = Z + 20.0                                               # height above the start level
        j = int(abs(ys - 50.0).argmin())
        ridge = [float(rel[i, j]) for i in range(len(xs)) if 41.0 <= xs[i] <= 59.0]
        self.assertTrue(all(abs(v - 10.0 * math.tan(math.radians(30))) < 1e-6 for v in ridge))
        j2 = int(abs(ys - 45.0).argmin())                            # 5 mm in from the long edge
        i = int(abs(xs - 50.0).argmin())
        self.assertAlmostEqual(float(rel[i, j2]), 5.0 * math.tan(math.radians(30)), 6)
        # capped taper
        xs, ys, Z, info = self._field([r], kind="taper", angle=30.0, taper_cap=3.0)
        self.assertAlmostEqual(info["peak_height"], 3.0, 6)

    def test_flat_and_ramp(self):
        r = self._rect()
        xs, ys, Z, info = self._field([r], kind="flat", height=4.0, base_height=1.0)
        self.assertAlmostEqual(info["peak_height"], 5.0, 6)          # base 1 + height 4
        self.assertAlmostEqual(float(Z.max()), 0.0, 6)
        inside = [float(Z[i, j]) for i in range(len(xs)) for j in range(len(ys))
                  if 31 < xs[i] < 69 and 41 < ys[j] < 59]
        self.assertTrue(inside and all(abs(v) < 1e-9 for v in inside))
        xs, ys, Z, info = self._field([r], kind="ramp", height=6.0, ramp_angle=0.0)
        j = int(abs(ys - 50.0).argmin())
        row = [float(Z[i, j]) for i in range(len(xs)) if 30.5 < xs[i] < 69.5]
        self.assertTrue(all(b >= a - 1e-9 for a, b in zip(row, row[1:])))
        self.assertAlmostEqual(row[-1] - row[0], 6.0 * (69 - 31) / 40.0, 1)

    def test_holes_and_islands(self):
        import Part as P
        outer = P.Wire(P.makeCircle(25, App.Vector(50, 50, 0)))
        inner = P.Wire(P.makeCircle(10, App.Vector(50, 50, 0)))
        ring = self._obj(P.makeFace([outer, inner], "Part::FaceMakerBullseye"), "Ring")
        xs, ys, Z, info = self._field([ring], kind="dome", height=6.0)
        self.assertAlmostEqual(info["D"], 7.5, delta=0.03)                    # widest inset of the ring
        self.assertAlmostEqual(info["peak_height"], 6.0, 6)
        j = int(abs(ys - 50.0).argmin())
        i = int(abs(xs - 50.0).argmin())
        self.assertAlmostEqual(float(Z[i, j]), -6.0, 6)              # hole stays at the background
        k = int(abs(xs - 67.5).argmin())                             # crest of the ring (r = 17.5)
        self.assertGreater(float(Z[k, j]), -0.5)
        # two separate islands: both get a full dome
        a, b = self._circle(10, (25, 50)), self._circle(10, (75, 50))
        xs, ys, Z, info = self._field([a, b], kind="dome", height=5.0)
        j = int(abs(ys - 50.0).argmin())
        self.assertAlmostEqual(float(Z[int(abs(xs - 25.0).argmin()), j]), 0.0, 6)
        self.assertAlmostEqual(float(Z[int(abs(xs - 75.0).argmin()), j]), 0.0, 6)
        self.assertAlmostEqual(float(Z[int(abs(xs - 50.0).argmin()), j]), -5.0, 6)

    def test_solid_valid_inside_stock(self):
        import relief
        obj, info = relief.create_relief(self.job, [self._rect()], kind="flat", height=4.0, cell=1.0)
        s = obj.Shape
        self.assertTrue(s.isValid())
        self.assertEqual(len(s.Solids), 1)
        bb = s.BoundBox
        self.assertAlmostEqual(bb.ZMin, -20.0, 6)                    # bottom at the stock bottom
        self.assertLessEqual(bb.ZMax, 1e-6)                          # top at or below the stock top
        self.assertAlmostEqual(bb.XMin, 0.0, 6)
        self.assertAlmostEqual(bb.XMax, 100.0, 6)
        self.assertAlmostEqual(bb.YMax, 100.0, 6)
        self.assertAlmostEqual(s.Volume, 100 * 100 * 16 + 40 * 20 * 4, delta=50)
        names = [m.Name for m in self.cam.model_objects(self.job)]
        self.assertEqual(names, [obj.Name])                          # placeholder gone, relief is the model
        # dome stays inside too, and a sunk relief (start below the top) keeps the surround at the top
        obj2, info2 = relief.create_relief(self.job, [self._circle()], kind="dome", height=10.0,
                                           combine="subtract", cell=1.0)
        self.assertIs(obj2, obj)                                     # same relief object updated
        self.assertTrue(obj2.Shape.isValid())

    def test_limit_to_stock_top(self):
        xs, ys, Z, info = self._field([self._circle()], kind="dome", height=10.0, top_at_stock=False,
                                      start=0.0)
        self.assertTrue(info["clipped"])
        self.assertAlmostEqual(float(Z.max()), 0.0, 6)
        xs, ys, Z, info = self._field([self._circle()], kind="dome", height=10.0, top_at_stock=False,
                                      start=0.0, limit_to_stock=False)
        self.assertFalse(info["clipped"])
        self.assertAlmostEqual(float(Z.max()), 10.0, 6)
        # sunk below the stock top: nothing sticks out
        xs, ys, Z, info = self._field([self._circle()], kind="dome", height=10.0, top_at_stock=False,
                                      start=-15.0)
        self.assertAlmostEqual(float(Z.max()), -5.0, 6)
        self.assertAlmostEqual(info["background_z"], -15.0, 6)

    def test_combine_modes(self):
        import relief
        obj, _ = relief.create_relief(self.job, [self._circle(10, (25, 50))], kind="dome", height=5.0, cell=1.0)
        xs, ys, Z, _i = relief.decode_grid(getattr(obj, relief.GRID_PROP))[0:3] + (None,)
        j = int(abs(ys - 50.0).argmin())
        self.assertAlmostEqual(float(Z[int(abs(xs - 25.0).argmin()), j]), 0.0, 6)
        # Merge a flat pad elsewhere: the dome survives, the pad rises to the stock top
        obj, info = relief.create_relief(self.job, [self._rect(60, 40, 90, 60)], kind="flat", height=3.0,
                                         combine="merge", cell=1.0)
        self.assertEqual(info["existing"].Name, obj.Name)
        xs, ys, Z = relief.decode_grid(getattr(obj, relief.GRID_PROP))
        j = int(abs(ys - 50.0).argmin())
        at = lambda x: float(Z[int(abs(xs - x).argmin()), j])
        self.assertAlmostEqual(at(25.0), 0.0, 6)
        self.assertAlmostEqual(at(75.0), 0.0, 6)
        self.assertAlmostEqual(at(50.0), -5.0, 6)                    # background of the first relief
        # Subtract 2 mm from the pad
        obj, _ = relief.create_relief(self.job, [self._rect(60, 40, 90, 60)], kind="flat", height=2.0,
                                      combine="subtract", cell=1.0)
        xs, ys, Z = relief.decode_grid(getattr(obj, relief.GRID_PROP))
        self.assertAlmostEqual(float(Z[int(abs(xs - 75.0).argmin()), j]), -2.0, 6)
        self.assertAlmostEqual(float(Z[int(abs(xs - 25.0).argmin()), j]), 0.0, 6)
        # Add 2 mm over the dome (limit off lets it rise above the stock top)
        obj, _ = relief.create_relief(self.job, [self._circle(10, (25, 50))], kind="flat", height=2.0,
                                      combine="add", limit_to_stock=False, cell=1.0)
        xs, ys, Z = relief.decode_grid(getattr(obj, relief.GRID_PROP))
        self.assertAlmostEqual(float(Z[int(abs(xs - 25.0).argmin()), j]), 2.0, 6)
        self.assertEqual(len([m for m in self.cam.model_objects(self.job)]), 1)

    def test_wizard_values_mapping(self):
        import relief
        relief_kwargs = relief.wizard_kwargs
        kw = relief_kwargs("dome_a", 5.0, 40.0, 1.0, True, 0.0, "merge", True, 0.0, 2.0)
        self.assertEqual((kw["kind"], kw["dome_by"], kw["angle"], kw["cell_scale"]), ("dome", "angle", 40.0, 2.0))
        kw = relief_kwargs("taper", 3.0, 30.0, 0.0, True, 0.0, "add", True, 0.0)
        self.assertEqual((kw["kind"], kw["taper_cap"]), ("taper", 3.0))
        kw = relief_kwargs("dome_h", 5.0, 40.0, 0.0, True, 0.0, "add", True, 0.0)
        self.assertEqual((kw["kind"], kw["dome_by"], kw["taper_cap"]), ("dome", "height", 0.0))

    def test_3d_ops_on_relief(self):
        import time
        import relief
        cam = self.cam
        if not cam.ocl_available():
            self.skipTest("OpenCamLib not installed")
        obj, info = relief.create_relief(self.job, [self._circle()], kind="dome", height=10.0)  # default grid
        self.assertTrue(cam.heavy_model(self.job))
        t = time.time()
        fin, _ = cam.create_3d_finish(self.job, cam.find_tool("101"), quality="draft")
        pts = _cut_points(fin)
        self.assertGreater(len(pts), 100)
        self.assertEqual(str(fin.BoundBox), "Stock")
        zs = [p[2] for p in pts]
        self.assertGreater(max(zs), -0.6)                            # reaches the dome top (0)
        self.assertLess(min(zs), -9.0)                               # and the cut-down background
        centre = [p for p in pts if (p[0] - 50) ** 2 + (p[1] - 50) ** 2 < 4]
        self.assertTrue(centre and all(p[2] >= -0.2 for p in centre))
        rough, _ = cam.create_3d_rough(self.job, cam.find_tool("201"))   # heavy model -> raster layers
        self.assertEqual(rough.Proxy.__class__.__name__, "ObjectSurface")
        self.assertGreater(len(_cut_points(rough)), 100)
        self.assertLess(time.time() - t, 60.0)
        self.assertIn("G1", _post_gcode(self.job, self.test_dir))


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestC2DImport(unittest.TestCase):
    """Carbide Create project import: vectors, stock and contour / pocket / V-carve toolpaths."""

    setUp = TestAdvancedOps.setUp
    tearDown = TestAdvancedOps.tearDown

    def _file(self, data=None, sqlite=False):
        import c2d_fixture as fx
        p = os.path.join(self.test_dir, "p_sqlite.c2d" if sqlite else "p.c2d")
        (fx.write_sqlite if sqlite else fx.write_json)(p, data or fx.project())
        return p

    def test_import_into_job(self):
        import c2d_import
        rep = c2d_import.import_c2d(self._file(), doc=self.doc, job=self.job)
        self.assertEqual(len(rep["vectors"]), 3)
        self.assertEqual(rep["warnings"], [])
        r = rep["vectors"][0].Shape.BoundBox
        self.assertEqual([round(v, 3) for v in (r.XMin, r.YMin, r.XMax, r.YMax)], [20, 20, 120, 100])
        circ = rep["vectors"][1].Shape
        self.assertTrue(circ.isClosed())
        self.assertAlmostEqual(circ.BoundBox.XLength, 20.0, delta=0.05)
        self.assertEqual(r.ZMin, 0.0)
        self.assertEqual([o.Label for o in rep["ops"]], ["Hole", "Outside", "Pocket_C2"])
        hole, outside, pocket = rep["ops"]
        self.assertEqual((hole.Side, outside.Side), ("Inside", "Outside"))
        self.assertAlmostEqual(hole.FinalDepth.Value, -12.7, places=3)
        self.assertAlmostEqual(pocket.FinalDepth.Value, -4.0, places=3)
        self.assertAlmostEqual(hole.StepDown.Value, 1.5, places=3)
        for op in rep["ops"]:
            self.assertGreater(len(op.Path.Commands), 10, op.Label)
        self.assertAlmostEqual(hole.ToolController.HorizFeed.Value, 1800, delta=0.5)    # FreeShapeoko: mm/min
        self.assertAlmostEqual(hole.ToolController.VertFeed.Value, 300, delta=0.5)
        self.assertEqual(pocket.ToolController.ToolNumber, 2)            # a different bit gets its own controller
        # the inside cut stays inside the 20 mm circle, the outside cut stays outside the rectangle
        pts = [(c.Parameters.get("X"), c.Parameters.get("Y")) for c in hole.Path.Commands
               if c.Name == "G1" and "X" in c.Parameters and "Y" in c.Parameters]
        self.assertTrue(pts and all(((x - 60) ** 2 + (y - 60) ** 2) ** 0.5 < 10.0 + 1e-3 for x, y in pts))
        opts = [(c.Parameters.get("X"), c.Parameters.get("Y")) for c in outside.Path.Commands
                if c.Name == "G1" and "X" in c.Parameters and "Y" in c.Parameters]

        def dist(x, y):
            return (max(20 - x, 0, x - 120) ** 2 + max(20 - y, 0, y - 100) ** 2) ** 0.5
        self.assertTrue(opts and all(dist(x, y) > 3.0 for x, y in opts))        # 6.35 mm bit: radius 3.175

    def test_new_job_from_file_stock_and_sqlite(self):
        import c2d_import
        for sqlite in (False, True):
            rep = c2d_import.import_c2d(self._file(sqlite=sqlite), new_job=True)
            try:
                bb = rep["job"].Stock.Shape.BoundBox
                self.assertEqual([round(v, 2) for v in (bb.XLength, bb.YLength, bb.ZLength)], [200.0, 150.0, 12.7])
                self.assertEqual((round(bb.XMin, 3), round(bb.YMin, 3), round(bb.ZMax, 3)), (0.0, 0.0, 0.0))
                self.assertEqual(len(rep["vectors"]), 3)
                self.assertEqual(len(rep["ops"]), 3, rep["warnings"])
                self.assertEqual(rep["format"], "sqlite" if sqlite else "json")
            finally:
                App.closeDocument(rep["doc"].Name)

    def test_unsupported_and_open_shapes_reported(self):
        import c2d_import
        import c2d_fixture as fx
        data = fx.project(
            [fx.rect("{r1}", 10, 10, 50, 50), fx.open_line("{l1}", 0, 0, 30, 0)],
            [fx.toolpath("Cut", ["{r1}", "{l1}"], offset=1, tool=9999),
             fx.toolpath("Drill it", ["{r1}"], kind="drill"),
             fx.toolpath("Off", ["{r1}"], enabled=False),
             fx.toolpath("Nowhere", ["{missing}"])])
        data["TOOLPATH_GROUP_OBJECTS"][0]["TOOLPATH_OBJECTS"][0]["elements"][0]["tab_u"] = [0.2]
        data["TEXT_OBJECTS"] = [{"text": "hi"}]
        rep = c2d_import.import_c2d(self._file(data), doc=self.doc, job=self.job)
        text = " | ".join(rep["warnings"])
        self.assertEqual([o.Label for o in rep["ops"]], ["Cut_Tabs"])      # its tab became a Tag dressup
        self.assertNotIn("tabs are not imported", text)
        for needle in ("1 open shape(s) skipped", "tool #9999 is not in the library",
                       "drill toolpaths are not imported", "disabled in Carbide Create", "were not found",
                       "1 text object(s)"):
            self.assertIn(needle, text)
        none = c2d_import.import_c2d(self._file(data), doc=self.doc, job=self.job, make_toolpaths=False)
        self.assertEqual((len(none["vectors"]), none["ops"]), (2, []))

    def test_tabs_become_a_tag_dressup(self):
        import c2d_import
        import c2d_fixture as fx
        import simulation
        data = fx.project([fx.rect("{r1}", 20, 20, 120, 100)],
                          [fx.toolpath("Outside", ["{r1}"], offset=1, depth=6.0)])
        # tab_u is the fraction of the sub-path length from its start: 100 mm bottom edge, 80 mm right edge
        data["TOOLPATH_GROUP_OBJECTS"][0]["TOOLPATH_OBJECTS"][0]["elements"][0].update(
            {"tab_index": [0, 0], "tab_u": [50.0 / 360.0, 225.0 / 360.0]})   # (70, 20) and (75, 100)
        rep = c2d_import.import_c2d(self._file(data), doc=self.doc, job=self.job)
        self.assertEqual([o.Label for o in rep["ops"]], ["Outside_Tabs"], rep["warnings"])
        self.assertEqual(rep["warnings"], [])
        tags = rep["ops"][0]
        self.assertEqual((round(tags.Width.Value, 3), round(tags.Height.Value, 3)), (12.0, 3.0))
        self.assertEqual(len(tags.Positions), 2)
        self.assertEqual(list(tags.Disabled), [])
        self.assertEqual([o.Label for o in self.job.Operations.Group], ["Outside_Tabs"])   # the base op left the list
        pts = sorted((round(p.x, 1), round(p.y, 1)) for p in tags.Positions)
        self.assertEqual(pts, [(70.0, 16.8), (75.0, 103.2)])      # moved onto the path, one bit radius outside
        # the path really has a raised section at each tab: the final pass is -6, the tab top is -3
        zs = [c.Parameters["Z"] for c in tags.Path.Commands if c.Name in ("G0", "G1") and "Z" in c.Parameters]
        self.assertAlmostEqual(min(zs), -6.0, places=3)
        self.assertTrue(any(abs(z + 3.0) < 1e-3 for z in zs))
        s = simulation.from_job(self.job)
        self.assertEqual([t.label for t in s.toolpaths], ["Outside_Tabs"])
        # in the simulated stock the groove is full depth away from the tab and 3 mm shallower on it
        h = s.state(s.total_steps())
        ring = 3.175
        self.assertLess(h.z_at(45.0, 20.0 - ring), -5.5)       # bottom edge, away from the tab: full depth
        self.assertGreater(h.z_at(70.0, 20.0 - ring), -3.5)    # on the tab: left 3 mm high
        self.assertLess(h.z_at(45.0, 100.0 + ring), -5.5)
        self.assertGreater(h.z_at(75.0, 100.0 + ring), -3.5)

    def test_vcarve_toolpath(self):
        import c2d_import
        import c2d_fixture as fx
        data = fx.project([fx.rect("{r1}", 20, 20, 80, 60)],
                          [fx.toolpath("Letters", ["{r1}"], kind="vcarve", depth=2.0, tool=301)])
        rep = c2d_import.import_c2d(self._file(data), doc=self.doc, job=self.job)
        self.assertGreaterEqual(len(rep["ops"]), 1, rep["warnings"])
        self.assertTrue(all(len(o.Path.Commands) > 5 for o in rep["ops"]))
        zmin = min(c.Parameters["Z"] for o in rep["ops"] for c in o.Path.Commands
                   if c.Name == "G1" and "Z" in c.Parameters)
        self.assertGreaterEqual(zmin, -2.0 - 1e-3)

    def test_open_hook_creates_document(self):
        import c2d_import
        doc = c2d_import.open(self._file())
        try:
            self.assertEqual(len([o for o in doc.Objects if o.Name.startswith("C2DVector")]), 3)
        finally:
            App.closeDocument(doc.Name)


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestSimulationFromJob(unittest.TestCase):
    """Material-removal simulation of a real job: toolpaths, bits, cut depths, run-time estimate."""

    setUp = TestAdvancedOps.setUp
    tearDown = TestAdvancedOps.tearDown
    _square_sketch = TestAdvancedOps._square_sketch

    def _job_with_ops(self):
        cam = self.cam
        sk = self._square_sketch(30, 70)
        t201, t102 = cam.find_tool("201"), cam.find_tool("102")
        pocket, _ = cam.create_pocket(self.job, [sk], t201, 4.0, name="Pocket")
        prof, _ = cam.create_profile(self.job, [sk], t102, 6.0, side="Outside", name="Cutout")
        self.doc.recompute()
        return pocket, prof

    def test_workflow_status(self):
        import workflow
        for o in [o for o in self.doc.Objects if o.TypeId.startswith("Sketcher::")]:
            self.doc.removeObject(o.Name)                       # start with nothing drawn
        st = {s["id"]: s for s in workflow.status(self.doc)}
        self.assertTrue(st["job"]["done"])
        self.assertFalse(st["design"]["done"], [(o.Name, o.TypeId, o.Label) for o in workflow._shapes(self.doc, self.job)])
        self.assertTrue(st["design"]["current"])
        self.assertEqual(workflow.progress(list(st.values())), (1, 5))
        sk = self._square_sketch(30, 70)
        st = {s["id"]: s for s in workflow.status(self.doc)}
        self.assertTrue(st["design"]["done"], st["design"])
        self.assertTrue(st["toolpaths"]["current"])
        pocket, _ = self.cam.create_pocket(self.job, [sk], self.cam.find_tool("201"), 2.0, name="Pocket")
        self.doc.recompute()
        st = {s["id"]: s for s in workflow.status(self.doc)}
        self.assertTrue(st["toolpaths"]["done"])
        self.assertIn("Pocket", st["toolpaths"]["detail"])
        self.assertTrue(st["simulate"]["current"])
        workflow.mark_simulated(self.doc)
        st = {s["id"]: s for s in workflow.status(self.doc)}
        self.assertTrue(st["post"]["current"])
        out = os.path.join(tempfile.mkdtemp(), "job.nc")
        open(out, "w").write("G0 X0\n")
        workflow.mark_posted(self.job, out)
        steps = workflow.status(self.doc)
        st = {s["id"]: s for s in steps}
        self.assertTrue(st["post"]["done"])
        self.assertTrue(st["machine"]["current"])
        self.assertIn("job.nc", st["machine"]["detail"])
        self.assertEqual(workflow.progress(steps), (5, 5))
        self.assertTrue(all(s["help"] and s["commands"] for s in steps))
        self.assertEqual(workflow.status(None)[0]["current"], True)          # no document: job setup first

    def test_chipload_check(self):
        import feed_check
        pocket, prof = self._job_with_ops()
        self.assertEqual(feed_check.job_feed_warnings(self.job), [])         # table defaults are in range
        tc = pocket.ToolController
        base = tc.HorizFeed.Value
        tc.HorizFeed = base * 4
        w = feed_check.job_feed_warnings(self.job)
        self.assertEqual(len(w), 1)
        self.assertIn("Pocket", w[0])
        self.assertIn("breakage", w[0])
        tc.HorizFeed = base * 0.2
        w = feed_check.job_feed_warnings(self.job)
        self.assertIn("rubbing", w[0])
        tc.HorizFeed = base
        tc.VertFeed = tc.VertFeed.Value * 3
        self.assertIn("plunge rate", feed_check.job_feed_warnings(self.job)[0])
        tc.VertFeed = tc.VertFeed.Value / 3
        self.assertEqual(feed_check.job_feed_warnings(self.job), [])
        r = feed_check.judge(1000, 0, 2, {"rpm": 18000, "feed_mm_min": 1000})   # no spindle speed: nothing to judge
        self.assertEqual(r, (None, ""))

    def test_from_job(self):
        import simulation as sim
        pocket, prof = self._job_with_ops()
        s = sim.from_job(self.job, cell=0.5)
        self.assertEqual([t.label for t in s.toolpaths], ["Pocket", "Cutout"])
        self.assertEqual([t.enabled for t in s.toolpaths], [True, True])
        self.assertNotEqual(s.toolpaths[0].tool_number, s.toolpaths[1].tool_number)
        self.assertAlmostEqual(s.toolpaths[0].bit.radius, 3.175, places=2)
        self.assertLess(s.toolpaths[1].bit.radius, s.toolpaths[0].bit.radius)
        self.assertEqual((s.base.top, s.base.bottom), (0.0, -20.0))
        self.assertTrue(all(len(t.moves) > 20 for t in s.toolpaths))
        self.assertTrue(all(m.length() <= 4.0 + 1e-6 for t in s.toolpaths for m in t.moves if not m.rapid))
        end = s.state(s.total_steps())
        self.assertAlmostEqual(end.z_at(50, 50), -4.0, places=2)               # pocket floor
        self.assertEqual(end.z_at(50, 50.0), end.z_at(40, 60))
        self.assertLess(end.z_at(28.2, 50), -5.9)                             # contour groove beside the square
        self.assertEqual(end.z_at(5, 5), 0.0)                                  # untouched
        self.assertGreater(end.volume_removed(), 38 * 38 * 4 * 0.9)
        # the pocket alone only reaches -4
        s.set_enabled({"Pocket"})
        self.assertGreaterEqual(s.state(s.total_steps()).z.min(), -4.0 - 1e-6)
        s.set_enabled({"Pocket", "Cutout"})

    def test_estimate_matches_feed_lengths(self):
        import simulation as sim
        pocket, prof = self._job_with_ops()
        s = sim.from_job(self.job)
        s.tool_change_s, s.spinup_s = 30.0, 3.0
        times = s.times()
        self.assertEqual(len(times), 2)
        cut_s = 0.0
        for t in s.toolpaths:
            cut_s += sum(m.length() / m.feed * 60 for m in t.moves if not m.rapid)
        self.assertGreater(times[0][1] + times[1][1], cut_s)                    # + rapids + change + spin-up
        self.assertLess(times[0][1] + times[1][1], cut_s * 1.5 + 120)
        self.assertAlmostEqual(s.total_seconds(), times[0][1] + times[1][1], places=6)
        self.assertGreater(times[1][1], s.toolpaths[1].seconds(s.rapid) + 30)   # 102 follows 201: bit change
        # feeds really are the tool controllers' (mm/min numbers): the cut moves carry them
        feeds = {round(m.feed, 1) for m in s.toolpaths[0].moves if not m.rapid}
        tc = pocket.ToolController
        self.assertTrue({round(tc.HorizFeed.Value, 1), round(tc.VertFeed.Value, 1)} & feeds, (feeds, tc.HorizFeed.Value))

    def test_collision_checks_on_job_and_gcode(self):
        import collisions
        pocket, prof = self._job_with_ops()
        cam = self.cam
        st = collisions.Settings()
        area = cam.face_feature(self.doc, cam.faces_from_objects([self.doc.getObject("Sq")]))
        cam.create_adaptive_clearing(self.job, area, cam.find_tool("201"), 6.0, name="Rough")
        cam.create_flat_bottom_vcarve(self.job, [self.doc.getObject("Sq")], cam.find_tool("301"),
                                      cam.find_tool("102"), 3.0)
        self.doc.recompute()
        ok = collisions.job_issues(self.job, st)
        self.assertEqual([i.message() for i in ok], [], "normal operations must not raise false alarms")
        text = _post_gcode(self.job, self.test_dir)
        lines = text.splitlines()
        self.assertEqual([i.message() for i in collisions.check_gcode(lines, self.job, st)], [])
        # a 102 (3.175 mm, 12.7 mm flutes) cutting 18 mm deep, and a cut-out 4 mm below the 20 mm stock
        deep, _ = cam.create_profile(self.job, [self._square_sketch(10, 20)], cam.find_tool("102"), 18.0,
                                     side="Outside", name="DeepCut")
        through, _ = cam.create_profile(self.job, [self._square_sketch(75, 90)], cam.find_tool("201"), 24.0,
                                        side="Outside", name="TooDeep")
        self.doc.recompute()
        issues = collisions.job_issues(self.job, st)
        got = {(i.label, i.kind) for i in issues}
        self.assertIn(("DeepCut", "flute"), got, got)
        self.assertIn(("TooDeep", "bottom"), got, got)
        self.assertEqual({i.label for i in issues}, {"DeepCut", "TooDeep"})
        bottom = [i for i in issues if i.kind == "bottom"][0]
        self.assertAlmostEqual(bottom.worst, 4.0, delta=0.3)
        self.assertEqual(bottom.severity, "error")
        # the posted G-code of the same job is flagged the same way (bits looked up by tool number)
        gissues = collisions.check_gcode(_post_gcode(self.job, self.test_dir).splitlines(), self.job, st)
        gkinds = {i.kind for i in gissues}
        self.assertTrue({"flute", "bottom"} <= gkinds, [i.message() for i in gissues])
        self.assertTrue(all(i.line for i in gissues))
        # switched off -> nothing
        self.assertEqual(collisions.job_issues(self.job, collisions.Settings(enabled=False)), [])

    def test_dressups_are_kept_simulated_and_posted_once(self):
        """A Tag dressup has no ToolController of its own: it must not be pruned, its base op must not be cut twice."""
        import simulation as sim
        import collisions
        import Path.Dressup.Tags as Tags
        cam = self.cam
        prof, _ = cam.create_profile(self.job, [self._square_sketch(30, 70)], cam.find_tool("201"), 6.0,
                                     side="Outside", name="Cutout")
        pocket, _ = cam.create_pocket(self.job, [self._square_sketch(40, 60)], cam.find_tool("102"), 2.0, name="Pocket")
        self.doc.recompute()
        d = Tags.Create(prof, "Tabs")
        self.doc.recompute()
        self.assertIsNone(getattr(d, "ToolController", None))
        self.assertIs(cam.tool_controller_of(d), prof.ToolController)
        self.assertTrue(cam.operation_is_usable(d))
        self.assertEqual(cam.shadowed_ops(list(self.job.Operations.Group)), {"Cutout"})
        before = [o.Name for o in self.job.Operations.Group]
        self.assertEqual(cam.prune_invalid_operations(self.job), 0)
        self.assertEqual([o.Name for o in self.job.Operations.Group], before)
        s = sim.from_job(self.job, cell=0.5)
        self.assertEqual(sorted(t.label for t in s.toolpaths), ["Pocket", "Tabs"])           # base op not counted twice
        tabs = [t for t in s.toolpaths if t.label == "Tabs"][0]
        self.assertEqual(tabs.tool_number, prof.ToolController.ToolNumber)
        self.assertAlmostEqual(tabs.bit.radius, 3.175, places=2)
        self.assertEqual(collisions.job_issues(self.job, collisions.Settings()), [])
        g = _post_gcode(self.job, self.test_dir)
        ops = [l for l in g.splitlines() if l.startswith("; Operation") and "TC:" not in l and "Fixture" not in l]
        self.assertEqual(sorted(ops), ["; Operation: Pocket", "; Operation: Tabs"])
        self.assertEqual(g.count("M6 T"), 2)                                              # one tool change per bit
        # without the dressup the base op posts as usual
        self.doc.removeObject(d.Name)
        g2 = _post_gcode(self.job, self.test_dir)
        self.assertIn("; Operation: Cutout", g2)

    def test_ignores_unusable_ops_and_empty_job(self):
        import simulation as sim
        s = sim.from_job(self.job)
        self.assertEqual((s.toolpaths, s.total_steps(), s.total_seconds()), ([], 0, 0.0))
        ctrl = sim.SimController(s)
        self.assertEqual(ctrl.total_steps, 0)
        ctrl.playing = True
        self.assertFalse(ctrl.advance_time(0.1))
        self.assertFalse(ctrl.playing)


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestPostSettings(unittest.TestCase):
    """Sender presets and formatting flags -> PostProcessorArgs -> posted G-code."""

    setUp = TestAdvancedOps.setUp
    tearDown = TestAdvancedOps.tearDown
    _square_sketch = TestAdvancedOps._square_sketch

    def _two_tool_job(self):
        cam = self.cam
        area = cam.face_feature(self.doc, cam.faces_from_objects([self._square_sketch()]))
        cam.create_vcarve(self.job, area, cam.find_tool("301"), 2.0, name="V90")
        cam.create_vcarve(self.job, area, cam.find_tool("302"), 2.0, name="V60")

    def _post(self, settings):
        import post_settings
        from Path.Post.Processor import PostProcessorFactory
        self.job.PostProcessor = "freeshapeoko_grbl"
        self.job.PostProcessorOutputFile = os.path.join(self.test_dir, "out.nc")
        post_settings.apply_to_job(self.job, settings)
        data = PostProcessorFactory.get_post_processor(self.job, self.job.PostProcessor).export()
        return "".join(g for _sp, g in data)

    def test_presets_set_flags(self):
        import post_settings as ps
        cm = ps.build_args(ps.preset("carbide_motion"))
        self.assertNotIn("--m6-as-pause", cm)
        self.assertNotIn("--no-tool-change", cm)
        self.assertIn("--metric", cm)
        self.assertIn("--m6-as-pause", ps.build_args(ps.preset("ugs")))
        self.assertIn("--m6-as-pause", ps.build_args(ps.preset("cncjs")))
        self.assertEqual(ps.preset("gsender")["extension"], ".gcode")
        self.assertEqual(ps.preset("carbide_motion")["extension"], ".nc")
        imp = ps.build_args(dict(ps.DEFAULTS, safe_z_mm=25.4), imperial=True)
        self.assertIn("--imperial", imp)
        self.assertIn("--safe-z=1.0", imp)
        self.job.PostProcessorOutputFile = os.path.join(self.test_dir, "a.nc")
        ps.apply_to_job(self.job, ps.preset("gsender"))
        self.assertTrue(self.job.PostProcessorOutputFile.endswith("a.gcode"))

    def test_tool_change_modes(self):
        import post_settings as ps
        self._two_tool_job()
        cm = self._post(ps.preset("carbide_motion"))
        self.assertIn("M6 T", cm)
        self.assertNotIn("BitSetter", cm)
        ugs = self._post(ps.preset("ugs"))
        self.assertNotIn("M6", ugs)
        self.assertGreaterEqual(ugs.count("M0 ; Change to tool T"), 2)
        bs = self._post(dict(ps.preset("carbide_motion"), tool_change="m6_bitsetter"))
        self.assertIn("M0 ; Pause for BitSetter", bs)
        none = self._post(dict(ps.preset("carbide_motion"), tool_change="none"))
        self.assertNotIn("M6", none)

    def test_formatting_flags(self):
        import re
        import post_settings as ps
        self._two_tool_job()
        g = self._post(dict(ps.DEFAULTS, line_numbers=True, comments=False, precision=2,
                            return_home=False, header="ignored when comments are off"))
        lines = [l for l in g.splitlines() if l.strip()]
        self.assertTrue(lines)
        self.assertTrue(all(re.match(r"^N\d+ ", l) for l in lines), lines[:5])
        self.assertNotIn(";", g)
        self.assertNotIn("(", g)
        self.assertNotIn("G0 X0 Y0", g)
        decimals = [len(m) for m in re.findall(r"[XYZ]-?\d+\.(\d+)", g)]
        self.assertTrue(decimals and max(decimals) <= 2)
        g2 = self._post(dict(ps.DEFAULTS, header="Walnut sign | 60 deg bit"))
        self.assertIn("; Walnut sign", g2)
        self.assertIn("; 60 deg bit", g2)
        self.assertIn("G0 X0 Y0", g2)
        self.assertFalse(re.search(r"^N\d+ ", g2, re.M))

    def test_custom_blocks(self):
        import post_settings as ps
        self._two_tool_job()
        base = dict(ps.DEFAULTS)
        plain = self._post(base)
        self.assertNotIn("Custom", plain)
        s = dict(base, header="Job {job} on {date}",
                 startup="G54\nG40 | G49", footer="M9 ; vac off",
                 tool_blocks=[{"match": "*", "before": "(next: T{tool} {tool_name})", "after": "(rpm {rpm} dia {tool_dia}{units} feed {feed} plunge {plunge})"},
                              {"match": "999", "before": "G4 P99", "after": ""}])
        g = self._post(s)
        lines = g.splitlines()
        self.assertIn("; Job %s on" % self.job.Label, g)
        self.assertNotIn("{", g.replace("{tool}", ""))                 # every placeholder resolved
        i = lines.index("; Startup sequence")
        self.assertEqual(lines[i + 1:i + 4], ["G54", "G40", "G49"])
        self.assertLess(lines.index("G54"), min(j for j, l in enumerate(lines) if l.startswith("G0 Z")))
        self.assertLess(i, min(j for j, l in enumerate(lines) if l.startswith("; Operation")))
        m6 = [j for j, l in enumerate(lines) if l.startswith("M6 T")]
        self.assertEqual(len(m6), 2)
        for j in m6:
            before = [k for k in range(j) if lines[k].startswith("(next: T")]
            self.assertTrue(before and max(before) < j, lines[j - 8:j + 1])
            self.assertTrue(lines[max(before) + 1].startswith("; Tool change to T"), lines[max(before):j + 1])
            after = [k for k in range(j, len(lines)) if lines[k].startswith("(rpm ")]
            self.assertTrue(after and min(after) > j)
            m3 = [k for k in range(j, len(lines)) if lines[k].startswith("M3 S")][0]
            self.assertLess(m3, min(after))                           # "after" is once the bit is running
        self.assertNotIn("G4 P99", g)                                  # rule for tool 999 never fires
        self.assertRegex(g, r"\(rpm \d+ dia [\d.]+mm feed [\d.]+ plunge [\d.]+\)")
        self.assertNotIn("feed {feed}", g)
        tc = self.job.Tools.Group[0]
        self.assertIn("feed %d plunge" % round(tc.HorizFeed.Value), g)
        end = [l for l in lines if l.strip()][-4:]
        self.assertEqual(end[-1], "M2 ; Program end")
        self.assertLess(lines.index("; Footer"), lines.index("M2 ; Program end"))
        self.assertGreater(lines.index("; Footer"), lines.index("; End of program"))
        # per-tool selection by number and by name
        only1 = self._post(dict(base, tool_blocks=[{"match": "1", "before": "G4 P1", "after": ""}]))
        self.assertEqual(only1.count("G4 P1\n"), 1)                    # tool 1 only, not tool 2
        by_name = self._post(dict(base, tool_blocks=[{"match": "#302", "before": "G4 P6", "after": ""}]))
        self.assertEqual(by_name.count("G4 P6\n"), 1)                  # matched on part of the tool name
        # comments off strips comment-only lines but keeps the real G-code
        nc = self._post(dict(s, comments=False))
        self.assertIn("G54", nc)
        self.assertNotIn("Startup sequence", nc)
        self.assertNotIn("(rpm", nc)
        # M6 omitted: the blocks still run around the (manual) change
        om = self._post(dict(base, tool_change="none", tool_blocks=[{"match": "*", "before": "G4 P7", "after": "G4 P8"}]))
        self.assertNotIn("M6", om)
        self.assertEqual((om.count("G4 P7\n"), om.count("G4 P8\n")), (2, 2))

    def test_adaptive_corner_feed(self):
        import post_settings as ps
        import simulation as sim
        import feed_check
        cam = self.cam
        sk = self._square_sketch(30, 70)
        inside, _ = cam.create_profile(self.job, [sk], cam.find_tool("201"), 3.0, side="Inside", name="In")
        outside, _ = cam.create_profile(self.job, [self._square_sketch(10, 90)], cam.find_tool("102"), 3.0,
                                        side="Outside", name="Out")
        self.doc.recompute()
        f_in = inside.ToolController.HorizFeed.Value
        f_out = outside.ToolController.HorizFeed.Value

        def feeds(g):
            return [float(l.split("F")[1].split()[0]) for l in g.splitlines()
                    if l.startswith(("G1", "G2", "G3")) and " F" in l]
        off = self._post(dict(ps.DEFAULTS))
        self.assertNotIn(round(f_in * 0.5, 1), [round(v, 1) for v in feeds(off)])
        cf = {"enabled": True, "min_pct": 50, "angle": 60, "distance": 2.0, "radius": 2.0}
        self.assertIn("--corner-feed=50,60,2,2", ps.build_args(dict(ps.DEFAULTS, corner_feed=cf)))
        on = self._post(dict(ps.DEFAULTS, corner_feed=cf))
        fs = [round(v, 1) for v in feeds(on)]
        self.assertGreaterEqual(fs.count(round(f_in * 0.5, 1)), 8)       # 4 sharp inside corners, in and out
        self.assertIn(round(f_out * 0.5, 1), fs)                         # 1/8" bit: corner arcs r 1.6 < 2 mm
        self.assertGreater(len(on.splitlines()), len(off.splitlines()))
        # Simulate's estimate follows the slow-down; the cut is the same
        t_off = sim.from_job(self.job, corner=None).total_seconds()
        s_on = sim.from_job(self.job, corner=cf)
        self.assertGreater(s_on.total_seconds(), t_off)
        # feeds check: 50 % is fine, 10 % in corners rubs
        self.assertEqual([w for w in feed_check.job_feed_warnings(self.job, corner=cf) if "corners" in w], [])
        low = feed_check.job_feed_warnings(self.job, corner=dict(cf, min_pct=10))
        self.assertTrue(any("in corners" in w and "rubbing" in w for w in low), low)

    def test_load_based_feed(self):
        import post_settings as ps
        import simulation as sim
        cam = self.cam
        pocket = cam.create_pocket(self.job, [self._square_sketch(30, 70)], cam.find_tool("201"), 3.0)
        pocket = pocket[0] if isinstance(pocket, tuple) else pocket
        self.doc.recompute()
        f0 = pocket.ToolController.HorizFeed.Value

        def feeds(g):
            return sorted({round(float(l.split("F")[1].split()[0]), 1) for l in g.splitlines()
                           if l.startswith(("G1", "G2", "G3")) and " F" in l and ("X" in l or "Y" in l)})
        off = self._post(dict(ps.DEFAULTS))
        lf = {"enabled": True, "min_pct": 60, "max_pct": 150, "nominal": 50, "step": 2.0}
        self.assertIn("--load-feed=60,150,50,2", ps.build_args(dict(ps.DEFAULTS, load_feed=lf)))
        on = self._post(dict(ps.DEFAULTS, load_feed=lf))
        f_on = feeds(on)
        f_off = feeds(off)
        self.assertIn(round(f0, 1), f_off)
        self.assertTrue(set(f_on) - set(f_off), f_on)
        self.assertTrue(any(round(f0 * 0.6, 1) - 0.1 <= v < f0 for v in f_on), f_on)   # slotting passes
        self.assertGreaterEqual(min(f_on), round(min(f_off) * 0.6, 1) - 0.1)
        self.assertLessEqual(max(f_on), round(f0 * 1.5, 1) + 0.1)
        # the cut itself is the same: same final XY points
        xy = lambda g: [l for l in g.splitlines() if l.startswith("G0")]
        self.assertEqual(xy(on), xy(off))
        # Simulate's run time follows
        t_off = sim.from_job(self.job, corner=None, load=None).total_seconds()
        t_on = sim.from_job(self.job, corner=None, load=lf).total_seconds()
        self.assertNotAlmostEqual(t_on, t_off, places=0)

    def test_rotary_job_posts_a_moves(self):
        import math
        import re
        import post_settings as ps
        import rotary
        import simulation as sim
        cam = self.cam
        plain_cut, _ = cam.create_pocket(self.job, [self._square_sketch(30, 70)], cam.find_tool("201"), 2.0,
                                         name="Band")
        self.doc.recompute()

        def a_words(g):
            return [l for l in g.splitlines() if l.startswith("G") and re.search(r"\bA-?\d", l)]
        flat = self._post(dict(ps.DEFAULTS))
        self.assertEqual(a_words(flat), [])
        rs = rotary.set_job(self.job, {"enabled": True, "diameter": 50, "length": 150})
        bb = self.job.Stock.Shape.BoundBox
        self.assertEqual([round(v, 2) for v in (bb.XLength, bb.YLength, bb.ZLength, bb.ZMax)],
                         [150.0, round(math.pi * 50, 2), 25.0, 0.0])
        self.assertEqual(rotary.get_job(self.job), rs)
        self.doc.recompute()
        g = self._post(dict(ps.DEFAULTS))
        moves = [l for l in g.splitlines() if re.match(r"G[0-3]\b", l)]
        self.assertIn("; Rotary: diameter 50 mm", g)
        self.assertFalse([l for l in moves if re.match(r"G[23]\b", l)])            # arcs became lines
        self.assertFalse([l for l in moves if re.search(r"\bY-?\d", l)])              # Y is now the A axis
        ang = [float(m) for l in moves if l.startswith("G1") for m in re.findall(r"\bA(-?[\d.]+)", l)]
        self.assertTrue(ang)
        # the 30..70 mm square band is 68.75..160.43 degrees round the cylinder (bit radius inside it)
        self.assertGreater(min(ang), 30 / (math.pi * 50) * 360 - 1e-3)
        self.assertLess(max(ang), 70 / (math.pi * 50) * 360 + 1e-3)
        zs = [float(m) for l in moves for m in re.findall(r"\bZ(-?[\d.]+)", l)]
        self.assertAlmostEqual(min(zs), 25.0 - 2.0, places=3)                          # Z0 on the rotation axis
        self.assertAlmostEqual(max(zs), 25.0 + 10.0, places=3)                         # safe Z lifted by the radius
        self.assertIn("G0 X0 A0 ; Return to origin", g)
        # an inch job still posts a rotary in mm (degrees and feeds must not be unit-converted)
        from Path.Post.Processor import PostProcessorFactory
        self.job.PostProcessorArgs = ps.build_args(dict(ps.DEFAULTS), imperial=True)
        gi = "".join(x for _s, x in PostProcessorFactory.get_post_processor(self.job, "freeshapeoko_grbl").export())
        self.assertIn("G21", gi)
        self.assertNotIn("G20", gi)
        self.assertIn("posted in millimetres", gi)
        mi = [l for l in gi.splitlines() if re.match(r"G[01]\b", l)]
        self.assertEqual(len(mi), len(moves))
        self.assertEqual([re.sub(r"F[\d.]+", "", l) for l in mi], [re.sub(r"F[\d.]+", "", l) for l in moves])
        # and the next flat inch job is in inches again
        rotary.set_job(self.job, dict(rs, enabled=False))
        gflat = "".join(x for _s, x in PostProcessorFactory.get_post_processor(self.job, "freeshapeoko_grbl").export())
        self.assertIn("G20", gflat)
        rotary.set_job(self.job, rs)
        # the rotary on the Y motor port: degrees written as Y
        rotary.set_job(self.job, dict(rs, output="port", zero="surface"))
        gp = self._post(dict(ps.DEFAULTS))
        self.assertEqual(a_words(gp), [])
        ys = [float(m) for l in gp.splitlines() if l.startswith("G1") for m in re.findall(r"\bY(-?[\d.]+)", l)]
        self.assertAlmostEqual(max(ys), max(ang), places=2)
        self.assertIn("G0 X0 Y0 ; Return to origin", gp)
        # Simulate keeps the flat layout
        s = sim.from_job(self.job, corner=None)
        self.assertEqual(s.base.bottom, -25.0)
        # switching rotary off posts flat again
        rotary.set_job(self.job, dict(rs, enabled=False))
        self.assertEqual(a_words(self._post(dict(ps.DEFAULTS))), [])

    def test_conditional_blocks(self):
        import post_settings as ps
        self._two_tool_job()                                   # T1 = #301 V-bit, T2 = #302 V-bit
        base = dict(ps.DEFAULTS)
        s = dict(base,
                 startup="G54\n#if tool_count > 1\nM8 ; multi-tool job\n#else\nM9 ; single tool\n#endif",
                 footer="#if metric and not bitsetter\n(metric footer)\n#endif\n#if imperial\n(inch footer)\n#endif",
                 tool_blocks=[{"match": "*", "before":
                               "#if first_tool\n(first {tool_index}/{tool_count} prev {prev_tool})\n"
                               "#elif tool_changed and not last_tool\n(middle)\n#else\n(last, prev {prev_tool})\n#endif",
                               "after": '#if tool_type == "vbit" and tool_dia > 3\n(vbit {tool_dia})\n#endif'}])
        g = self._post(s)
        lines = g.splitlines()
        self.assertIn("M8 ; multi-tool job", g)
        self.assertNotIn("single tool", g)
        self.assertNotIn("#if", g)
        self.assertNotIn("#endif", g)
        self.assertIn("(metric footer)", g)
        self.assertNotIn("inch footer", g)
        m6 = [j for j, l in enumerate(lines) if l.startswith("M6 T")]
        self.assertEqual(len(m6), 2)
        first = [l for l in lines if l.startswith("(first ")]
        last = [l for l in lines if l.startswith("(last,")]
        self.assertEqual(first, ["(first 1/%d prev 0)" % len([1 for _ in m6])])
        self.assertEqual(last, ["(last, prev 1)"])
        self.assertNotIn("(middle)", g)                               # two tool changes: first and last only
        self.assertLess(lines.index(first[0]), m6[0])
        self.assertLess(m6[0], lines.index(last[0]))
        self.assertEqual(sum(1 for l in lines if l.startswith("(vbit ")), 2)    # tool_type read from the bit
        # a single-tool job takes the other branch
        one = self._post(dict(s, tool_change="none"))
        self.assertIn("M8 ; multi-tool job", one)                      # tool_count is the job's, whatever the mode
        # a broken condition is reported in the file as a comment, the job still posts
        bad = self._post(dict(base, startup="G54\n#if nonsense == 1\nG4 P9\n#endif"))
        self.assertIn("; Custom block skipped:", bad)
        self.assertIn("unknown name 'nonsense'", bad)
        self.assertTrue(bad.rstrip().endswith("M2 ; Program end"))
        self.assertNotIn("G4 P9", bad)

    def test_tiled_post(self):
        import re
        import post_settings as ps
        import tiling
        self._two_tool_job()           # square 20..80 in a 100 x 100 stock
        paths = tiling.tile_job(self.job, 40.0, 5.0, os.path.join(self.test_dir, "big.nc"),
                                dict(ps.DEFAULTS))
        self.assertEqual([os.path.basename(p) for p in paths],
                         ["big_tile1of3.nc", "big_tile2of3.nc", "big_tile3of3.nc"])
        full = tiling.posted_gcode(self.job, dict(ps.DEFAULTS))
        full_min_z = min(float(v) for v in re.findall(r"Z(-?\d+(?:\.\d+)?)", full))
        for p in paths:
            text = open(p, encoding="utf-8").read()
            ys = [float(v) for v in re.findall(r"Y(-?\d+(?:\.\d+)?)", text)]
            self.assertTrue(ys and min(ys) >= -1e-4 and max(ys) <= 40.0 + 1e-4, p)
            self.assertGreaterEqual(text.count("M6 T"), 2)
            self.assertIn("G1", text)
            zs = [float(v) for v in re.findall(r"Z(-?\d+(?:\.\d+)?)", text)]
            self.assertGreaterEqual(min(zs), full_min_z - 1e-4)

        grid = tiling.tile_job(self.job, 60.0, 0.0, os.path.join(self.test_dir, "grid.nc"),
                               dict(ps.DEFAULTS), axis="XY", tile_x_mm=60.0)
        self.assertEqual(len(grid), 4)                 # 100 x 100 stock in 60 mm tiles: 2 x 2
        for p in grid:
            text = open(p, encoding="utf-8").read()
            for ax in "XY":
                vals = [float(v) for v in re.findall(ax + r"(-?\d+(?:\.\d+)?)", text.split("\n", 2)[2])]
                self.assertTrue(not vals or (min(vals) >= -1e-4 and max(vals) <= 60.0 + 1e-4), (p, ax))
            self.assertIn("set X zero", text)
            self.assertIn("set Y zero", text)
        xs = tiling.tile_job(self.job, 50.0, 0.0, os.path.join(self.test_dir, "wide.nc"), dict(ps.DEFAULTS), axis="X")
        self.assertEqual(len(xs), 2)


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestVCarveWizard(unittest.TestCase):
    """vcarve.py: sources (holes, open lines), depth analysis, natural / capped + flat clearing /
    start depth / engrave builds, edit-rebuild and remembered settings."""

    setUp = TestAdvancedOps.setUp
    tearDown = TestAdvancedOps.tearDown

    def _rect_sketch(self, x0, y0, x1, y1, name="R"):
        sk = self.doc.addObject("Sketcher::SketchObject", name)
        pts = [App.Vector(x0, y0, 0), App.Vector(x1, y0, 0), App.Vector(x1, y1, 0), App.Vector(x0, y1, 0)]
        for i in range(4):
            sk.addGeometry(Part.LineSegment(pts[i], pts[(i + 1) % 4]))
        self.doc.recompute()
        return sk

    def _line_sketch(self):
        sk = self.doc.addObject("Sketcher::SketchObject", "Line")
        sk.addGeometry(Part.LineSegment(App.Vector(10, 90, 0), App.Vector(60, 90, 0)))
        sk.addGeometry(Part.LineSegment(App.Vector(60, 90, 0), App.Vector(60, 70, 0)))
        self.doc.recompute()
        return sk

    def _zmin(self, ops):
        return min(p[2] for op in ops for p in _cut_points(op))

    def test_sources_holes_and_open_lines(self):
        import vcarve
        outer = self._rect_sketch(20, 20, 80, 80, "Outer")
        hole = self._rect_sketch(40, 40, 60, 60, "Hole")          # separate object, like an SVG path
        faces, wires, skipped = vcarve.split_sources([outer, hole, self._line_sketch(), self.job])
        self.assertEqual(len(faces), 1)
        self.assertEqual(len(faces[0].Wires), 2)                   # outline + hole
        self.assertAlmostEqual(faces[0].Area, 3600 - 400, 3)
        self.assertEqual(len(wires), 1)
        self.assertEqual(len(skipped), 1)
        # widest spot of the 20 mm ring is a corner: circle touching both outer walls and the hole's
        # corner, r = 20 * sqrt(2) / (1 + sqrt(2)) = 11.716
        self.assertAlmostEqual(vcarve.inscribed_radius(faces[0]), 20 * math.sqrt(2) / (1 + math.sqrt(2)), delta=0.02)

    def test_analysis_warns_about_wide_features_and_stock(self):
        import vcarve
        faces, _w, _s = vcarve.split_sources([self._rect_sketch(20, 20, 60, 60)])
        vbit = self.cam.find_tool("301")
        a = vcarve.analyze(faces, vbit, {}, self.job)
        self.assertAlmostEqual(a["widest_mm"], 40.0, delta=0.05)
        self.assertAlmostEqual(a["full_depth_mm"], 20.0 - 0.125, delta=0.05)
        self.assertAlmostEqual(a["reach_mm"], 3.175 - 0.125, 3)
        self.assertTrue(a["flat_areas"])
        self.assertTrue(any("too wide" in w for w in a["warnings"]))
        a2 = vcarve.analyze(faces, vbit, {"use_max_depth": True, "max_depth": 2.0, "clear_flats": True}, self.job)
        self.assertTrue(a2["uses_flat_clearing"])
        self.assertAlmostEqual(a2["planned_depth_mm"], 2.0, 6)
        self.assertEqual(a2["warnings"], [])
        a3 = vcarve.analyze(faces, vbit, {"use_max_depth": True, "max_depth": 2.0, "start_depth": 19.0}, self.job)
        self.assertTrue(any("stock thickness" in w for w in a3["warnings"]))

    def test_natural_vcarve_narrow_strip(self):
        import vcarve
        strip = self._rect_sketch(20, 40, 80, 44)                  # 4 mm wide
        ops, info = vcarve.build(self.job, [strip], {"quality": "fine"})
        self.assertEqual(len(ops), 1)
        op = ops[0]
        self.assertEqual(type(op.Proxy).__name__, "ObjectVcarve")
        self.assertAlmostEqual(op.Discretize, 0.1, 6)
        self.assertAlmostEqual(op.Colinear, 5.0, 6)
        self.assertAlmostEqual(self._zmin(ops), -(2.0 - 0.125), delta=0.05)
        self.assertAlmostEqual(info["full_depth_mm"], 1.875, delta=0.05)
        tag = vcarve.read_tag(op)
        self.assertEqual(tag["sources"], [strip.Name])
        self.assertEqual(tag["settings"]["quality"], "fine")
        self.assertTrue(self.cam.operation_is_usable(op))

    def test_capped_with_flat_clearing_and_start_depth(self):
        import vcarve
        sq = self._rect_sketch(20, 20, 60, 60)
        ops, info = vcarve.build(self.job, [sq], {"use_max_depth": True, "max_depth": 2.0, "clear_flats": True,
                                                  "start_depth": 1.5, "flat_tool": "102", "wall_stepdown": 1.0})
        names = [type(o.Proxy).__name__ for o in ops]
        self.assertEqual(len(ops), 3, names)
        pocket, vop, walls = ops
        self.assertEqual(pocket.ToolController.Tool.Diameter.Value, 3.175)
        self.assertAlmostEqual(pocket.StartDepth.Value, -1.5, 6)
        for op in ops:
            self.assertGreater(len(op.Path.Commands), 5, op.Label)
            self.assertAlmostEqual(self._zmin([op]), -3.5, delta=0.02, msg=op.Label)
        # the floor is inset so the end mill stays off the sloped wall: 2 mm * tan(45) + 1/8" radius
        self.assertGreaterEqual(min(p[0] for p in _cut_points(pocket)), 20 + 2.0 + 3.175 / 2 - 0.02)
        self.assertTrue(info["uses_flat_clearing"])
        gcode = _post_gcode(self.job, self.test_dir)
        self.assertIn("Z-3.5", gcode)

    def test_capped_without_clearing_is_single_vcarve(self):
        import vcarve
        ops, info = vcarve.build(self.job, [self._rect_sketch(20, 20, 60, 60)],
                                 {"use_max_depth": True, "max_depth": 1.0, "clear_flats": False, "stepdown": 0.5})
        self.assertEqual(len(ops), 1)
        self.assertAlmostEqual(self._zmin(ops), -1.0, delta=0.02)
        self.assertAlmostEqual(ops[0].StepDown.Value, 0.5, 6)
        self.assertTrue(any("uncut" in w for w in info["warnings"]))

    def test_open_lines_are_engraved(self):
        import vcarve
        ops, _info = vcarve.build(self.job, [self._line_sketch()], {"line_depth": 0.8})
        self.assertEqual(len(ops), 1)
        self.assertEqual(type(ops[0].Proxy).__name__, "ObjectEngrave")
        self.assertAlmostEqual(self._zmin(ops), -0.8, delta=0.02)

    def test_text_vcarve(self):
        import vcarve
        font = self.cam.default_font()
        if not font:
            self.skipTest("no font")
        text = self.cam.make_text(self.doc, "Ab", 20.0, font, 10, 10)
        ops, info = vcarve.build(self.job, [text], {"vbit": "302"})
        self.assertGreater(len(ops[0].Path.Commands), 20)
        self.assertGreater(info["faces"], 1)

    def test_holed_letters_never_crash_the_offset(self):
        """Face.makeOffset2D segfaulted FreeCAD (exit 139, Apple Silicon) on holed TrueType letters
        (B b d g p q 6 8 9 in Arial); cam_ops.safe_face rebuilds spline outlines as polylines. A native
        crash kills the whole run, so just surviving this loop is the assertion."""
        import vcarve
        font = self.cam.default_font()
        if not font:
            self.skipTest("no font")
        text = self.cam.make_text(self.doc, "Bbdgpq689", 20.0, font, 5, 10)
        raw = [f for f in text.Shape.Faces]
        self.assertGreater(len(raw), 4)
        faces = self.cam.faces_from_objects([text])
        self.assertEqual(len(faces), len(raw))
        for before, after in zip(raw, faces):
            self.assertAlmostEqual(after.Area, before.Area, delta=before.Area * 0.01)
            self.assertEqual(len(after.Wires), len(before.Wires))
            self.assertFalse(any(e.Curve.TypeId == "Part::GeomBSplineCurve" for e in after.Edges))
            self.assertGreater(vcarve.inscribed_radius(after), 0.2)
            for r in (0.1, 0.4, 1.0):
                try:
                    after.makeOffset2D(-r, join=0)          # raised errors are fine, a segfault is not
                except Exception:
                    pass
        faces2, _open, _skipped = vcarve.split_sources([text])
        self.assertEqual(len(faces2), len(raw))
        self.assertFalse(any(e.Curve.TypeId == "Part::GeomBSplineCurve" for f in faces2 for e in f.Edges))
        small = self.cam.make_text(self.doc, "g8", 20.0, font, 5, 60)
        ops, info = vcarve.build(self.job, [small], {"vbit": "302", "use_max_depth": True, "max_depth": 1.5,
                                                     "clear_flats": True})
        self.assertGreater(len(ops), 1)
        self.assertEqual(info["faces"], 2)

    def test_safe_face_keeps_lines_and_arcs(self):
        cam = self.cam
        rect = Part.Face(Part.makePolygon([App.Vector(0, 0, 0), App.Vector(10, 0, 0), App.Vector(10, 5, 0),
                                           App.Vector(0, 5, 0), App.Vector(0, 0, 0)]))
        self.assertIs(cam.safe_face(rect), rect)
        disc = Part.Face(Part.Wire(Part.makeCircle(5)))
        self.assertIs(cam.safe_face(disc), disc)
        pts = [App.Vector(0, 0, 0), App.Vector(10, 4, 0), App.Vector(20, 0, 0), App.Vector(10, -6, 0)]
        spline = Part.BSplineCurve()
        spline.buildFromPoles(pts, True, 3)              # periodic = closed blob
        w = Part.Wire([spline.toShape()])
        face = Part.Face(w)
        safe = cam.safe_face(face)
        self.assertFalse(any(e.Curve.TypeId == "Part::GeomBSplineCurve" for e in safe.Edges))
        self.assertAlmostEqual(safe.Area, face.Area, delta=face.Area * 0.01)

    def test_rebuild_replaces_ops_in_place(self):
        import vcarve
        sq = self._rect_sketch(20, 20, 60, 60)
        self.cam.create_vcarve(self.job, self.cam.face_feature(self.doc, self.cam.faces_from_objects(
            [self._rect_sketch(70, 70, 74, 90, "Other")])), self.cam.find_tool("301"), 1.0, name="Before")
        ops, _ = vcarve.build(self.job, [sq], {"use_max_depth": True, "max_depth": 2.0, "clear_flats": True})
        old_id = vcarve.read_tag(ops[0])["id"]
        n_objects = len(self.doc.Objects)
        new_ops, _ = vcarve.rebuild(self.job, ops[1], dict(vcarve.read_tag(ops[1])["settings"], max_depth=1.0))
        self.assertEqual(vcarve.group_ops(self.job, old_id), [])
        self.assertEqual(len(self.doc.Objects), n_objects)          # old ops + helper features deleted
        self.assertEqual(len(new_ops), 3)
        self.assertEqual(len(self.job.Operations.Group), 4)
        group = list(self.job.Operations.Group)
        self.assertEqual(group[0].Label, "Before")
        self.assertEqual(group[1:4], new_ops)
        self.assertAlmostEqual(self._zmin(new_ops), -1.0, delta=0.02)
        self.assertEqual(vcarve.tagged_op([sq, new_ops[2]]), new_ops[2])
        self.assertEqual([o.Label for o in new_ops], ["VCarve_Flat", "VCarve", "VCarve_Walls"])
        # a failing rebuild (not a V-bit) leaves the existing ops in place
        with self.assertRaises(RuntimeError):
            vcarve.rebuild(self.job, new_ops[0], dict(vcarve.read_tag(new_ops[0])["settings"], vbit="102"))
        self.assertEqual(list(self.job.Operations.Group)[1:4], new_ops)
        self.assertEqual([o.Label for o in new_ops], ["VCarve_Flat", "VCarve", "VCarve_Walls"])

    def test_remembered_settings(self):
        import vcarve
        try:
            vcarve.save_last({"vbit": "302", "max_depth": 4.0, "quality": "fine", "feed": 1234})
            s = vcarve.load_last()
            self.assertEqual((s["vbit"], s["max_depth"], s["quality"], s["feed"]), ("302", 4.0, "fine", None))
        finally:
            vcarve.clear_last()
        self.assertEqual(vcarve.load_last()["vbit"], vcarve.DEFAULTS["vbit"])


@unittest.skipUnless(FREECAD_AVAILABLE, "FreeCAD not available")
class TestVCarveSteppedWalls(unittest.TestCase):
    """Stepped V walls: max depth deeper than the V-bit's cone. An end mill clears terraces one cone height
    behind the V-bit, the V-bit cuts every wall level at its own angle, nothing gouges, the shank never cuts."""

    setUp = TestAdvancedOps.setUp
    tearDown = TestAdvancedOps.tearDown
    _rect_sketch = TestVCarveWizard._rect_sketch
    _zmin = TestVCarveWizard._zmin

    DEEP = {"use_max_depth": True, "max_depth": 8.0, "clear_flats": True, "flat_tool": "201",
            "wall_stepdown": 1.0, "finishing_pass": True}

    def _fmt_in(self, mm):
        return "{:.3f} in".format(mm / 25.4)

    def _vbit(self):
        return self.cam.find_tool("301")

    def _build(self, rect=(30, 30, 70, 70), **over):
        import vcarve
        sq = self._rect_sketch(*rect)
        settings = dict(self.DEEP)
        settings.update(over)
        ops, info = vcarve.build(self.job, [sq], settings)
        return sq, ops, info

    def test_default_and_analysis_text(self):
        import vcarve
        self.assertTrue(vcarve.DEFAULTS["stepped_walls"])
        self.assertTrue(vcarve.merged({})["stepped_walls"])
        faces, _w, _s = vcarve.split_sources([self._rect_sketch(0, 0, 101.6, 101.6)])
        # Joshua's case: 4 in square, #301, max depth 0.500 in, 0.039 in wall stepdown, finishing pass
        a = vcarve.analyze(faces, self._vbit(), {"use_max_depth": True, "max_depth": 12.7, "clear_flats": True,
                                                 "wall_stepdown": 0.039 * 25.4, "finishing_pass": True},
                           self.job, fmt=self._fmt_in)
        self.assertTrue(a["stepped_walls"])
        self.assertEqual(a["wall_passes"], 13)
        self.assertAlmostEqual(a["wall_depth_mm"], 12.7, 6)
        self.assertAlmostEqual(a["planned_depth_mm"], 12.7, 6)
        self.assertTrue(a["uses_flat_clearing"])
        self.assertEqual(len(a["warnings"]), 1, a["warnings"])
        self.assertIn("Walls will be stepped to 0.500 in in 13 passes", a["warnings"][0])
        self.assertIn("finishing pass", a["warnings"][0])
        self.assertNotIn("limited to that", a["warnings"][0])
        self.assertEqual(a["terraces"], len(vcarve.terrace_plan(self.cam.wall_pass_depths(12.7, 0.039 * 25.4), 3.05)))
        # within the cone: nothing changes, no stepping, no warning
        a2 = vcarve.analyze(faces, self._vbit(), {"use_max_depth": True, "max_depth": 2.0, "clear_flats": True},
                            self.job)
        self.assertFalse(a2["stepped_walls"])
        self.assertEqual(a2["warnings"], [])
        # option off: the old limit applies
        a3 = vcarve.analyze(faces, self._vbit(), {"use_max_depth": True, "max_depth": 12.7, "clear_flats": True,
                                                  "stepped_walls": False}, self.job, fmt=self._fmt_in)
        self.assertFalse(a3["stepped_walls"])
        self.assertAlmostEqual(a3["planned_depth_mm"], 3.05, delta=0.01)
        self.assertEqual(len(a3["warnings"]), 1)
        self.assertIn("deeper than this bit's V can reach", a3["warnings"][0])
        # no flat clearing: cannot step, says why
        a4 = vcarve.analyze(faces, self._vbit(), {"use_max_depth": True, "max_depth": 12.7, "clear_flats": False},
                            self.job)
        self.assertFalse(a4["stepped_walls"])
        self.assertTrue(any("Stepped V walls need" in w for w in a4["warnings"]))
        # a wall stepdown deeper than the cone is pulled back to the cone height
        a5 = vcarve.analyze(faces, self._vbit(), {"use_max_depth": True, "max_depth": 12.7, "clear_flats": True,
                                                  "wall_stepdown": 6.0}, self.job)
        self.assertEqual(a5["wall_passes"], 5)                    # ceil(12.7 / 3.05)
        self.assertTrue(any("stays continuous" in w for w in a5["warnings"]))

    def test_terrace_plan(self):
        import vcarve
        reach = 3.05
        depths = self.cam.wall_pass_depths(12.7, 1.0)
        self.assertEqual(len(depths), 13)
        self.assertAlmostEqual(depths[-1], 12.7, 9)
        plan = vcarve.terrace_plan(depths, reach)
        self.assertAlmostEqual(plan[-1][1], 12.7 - reach, 9)
        prev = 0.0
        for t_prev, t, d in plan:
            self.assertAlmostEqual(t_prev, prev, 9)
            self.assertAlmostEqual(t, d - reach, 9)               # terrace one cone height above its pass
            self.assertGreater(t - t_prev, vcarve.MIN_TERRACE_MM - 1e-9)
            self.assertLessEqual(t - t_prev, 1.0 + 1e-9)          # a single end mill layer
            prev = t
        self.assertEqual(vcarve.terrace_plan(self.cam.wall_pass_depths(3.0, 1.0), reach), [])
        # a sliver of a first layer is folded into the next terrace, the last one always stays
        plan2 = vcarve.terrace_plan([1.0, 3.06, 4.06], 3.05)
        self.assertEqual([round(t, 2) for _a, t, _d in plan2], [1.01])
        self.assertEqual(vcarve.terrace_plan([1.0, 3.06], 3.05), [(0.0, 3.06 - 3.05, 3.06)])

    def test_build_structure_and_gcode_geometry(self):
        import re
        import vcarve
        _sq, ops, info = self._build()
        self.assertTrue(info["stepped_walls"])
        labels = [o.Label for o in ops]
        n_terr = info["terraces"]
        self.assertGreater(n_terr, 3)
        self.assertEqual(labels[:n_terr], ["VCarve_Step{:02d}".format(i + 1) for i in range(n_terr)])
        self.assertEqual(labels[n_terr:], ["VCarve_Flat", "VCarve", "VCarve_Walls"])
        terraces, floor, vop, walls = ops[:n_terr], ops[n_terr], ops[n_terr + 1], ops[n_terr + 2]
        reach = 3.05
        # end mill layers tile the depth from the top to the floor with no gaps, each one layer thick
        last = 0.0
        for k, op in enumerate(terraces):
            self.assertAlmostEqual(-op.StartDepth.Value, last, 6)
            self.assertLessEqual(op.StartDepth.Value - op.FinalDepth.Value, 1.0 + 1e-6)
            self.assertAlmostEqual(op.StepDown.Value, op.StartDepth.Value - op.FinalDepth.Value, 6)
            last = -op.FinalDepth.Value
            self.assertEqual(op.ToolController.Tool.Diameter.Value, 6.35)
            # the terrace wall sits on the wall plane at its own bottom: inset = depth * tan(45) + tool radius
            xs = [p[0] for p in _cut_points(op)]
            self.assertGreaterEqual(min(xs), 30 + last + 3.175 - 0.02, op.Label)
            self.assertAlmostEqual(min(xs), 30 + last + 3.175, delta=0.05, msg=op.Label)
        self.assertAlmostEqual(last, 8.0 - reach, 6)
        self.assertAlmostEqual(-floor.StartDepth.Value, last, 6)
        self.assertAlmostEqual(-floor.FinalDepth.Value, 8.0, 6)
        self.assertAlmostEqual(min(p[0] for p in _cut_points(floor)), 30 + 8.0 + 3.175, delta=0.05)
        # the medial V-carve stays at the natural / cone depth for corners and narrow parts
        self.assertAlmostEqual(-vop.FinalDepth.Value, reach, delta=0.01)
        # wall G-code: every pass sits on the bit's angle; the flank meets the outline exactly at Z 0
        gcode = walls.Gcode
        levels = self.cam.wall_pass_depths(8.0, 1.0)
        depth_list = [float(m) for m in re.findall(r"(\d+\.\d+)", walls.Comment)]
        self.assertEqual(depth_list, [round(d, 2) for d in levels] + [round(levels[-1], 2)])    # + finishing lap
        z = None
        by_depth = {}
        for line in gcode:
            m = re.match(r"G1 Z(-?[\d.]+)", line)
            if m:
                z = float(m.group(1))
                continue
            m = re.match(r"G1 X([-\d.]+) Y([-\d.]+)", line)
            if m and z is not None:
                by_depth.setdefault(round(z, 4), []).append((float(m.group(1)), float(m.group(2))))
        self.assertEqual(sorted(by_depth, reverse=True), sorted({round(-d, 4) for d in levels}, reverse=True))
        tip_r = 0.125
        for zz, pts in by_depth.items():
            d = -zz
            inset = d * 1.0 + tip_r                                # tan(45 deg) = 1
            self.assertAlmostEqual(min(p[0] for p in pts), 30 + inset, delta=1e-3)
            self.assertAlmostEqual(max(p[0] for p in pts), 70 - inset, delta=1e-3)
            self.assertAlmostEqual(min(p[1] for p in pts), 30 + inset, delta=1e-3)
            # flank = tip + d*tan out to the outline at Z 0, never past it (no gouge)
            self.assertGreaterEqual(min(p[0] for p in pts) - (tip_r + d * 1.0), 30 - 1e-3)
        self.assertEqual(len(re.findall(r"G1 Z-8\.0000", "\n".join(gcode))), 2)         # full depth + finishing lap
        self.assertAlmostEqual(self._zmin([walls]), -8.0, 6)
        # every op is tagged and rebuilds together
        tags = {vcarve.read_tag(o)["id"] for o in ops}
        self.assertEqual(len(tags), 1)
        self.assertTrue(vcarve.read_tag(ops[0])["settings"]["stepped_walls"])

    def test_no_finishing_lap_without_finishing_pass(self):
        _sq, ops, _info = self._build(finishing_pass=False)
        walls = ops[-1]
        self.assertEqual(sum(1 for line in walls.Gcode if line.startswith("G1 Z-8.0000")), 1)

    def test_stepped_off_is_the_old_limited_carve(self):
        _sq, ops, info = self._build(stepped_walls=False)
        self.assertFalse(info["stepped_walls"])
        self.assertEqual([o.Label for o in ops], ["VCarve_Flat", "VCarve", "VCarve_Walls"])
        self.assertAlmostEqual(self._zmin(ops), -3.05, delta=0.02)
        self.assertTrue(any("limited to that" in w for w in info["warnings"]))

    def test_simulated_cut_wall_angle_depth_no_gouge_no_shank_cutting(self):
        import numpy as np
        import simulation as sim
        _sq, ops, info = self._build(rect=(30, 30, 70, 70))
        cell = 0.125
        s = sim.from_job(self.job, cell=cell, corner=None, load=None, max_cells=1_000_000)
        self.assertEqual([tp.bit.kind for tp in s.toolpaths],
                         ["EndMill"] * (info["terraces"] + 1) + ["VBit", "VBit"])
        h = s.base
        cone = 3.05
        worst_shank = -1e9
        for tp in s.toolpaths:
            for m in tp.moves:
                if m.rapid:
                    continue
                (x0, y0, z0), (x1, y1, z1) = m.p0, m.p1
                n = max(1, int(math.ceil(m.length() / (cell * 0.5))))
                for k in range(n + 1):
                    t = float(k) / n
                    x, y, z = x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z0 + (z1 - z0) * t
                    if tp.bit.kind == "VBit":
                        # stock standing higher than the cone's top inside the bit's radius is stock the
                        # cylinder above the cone would side-cut (the stamp removes it, a real bit would load up)
                        top = h.surface_max(x, y, tp.bit.radius - 0.5 * cell)
                        worst_shank = max(worst_shank, top - (z + cone))
                    h.stamp(tp.bit, x, y, z)
        self.assertLess(worst_shank, 2 * cell, "the V-bit's shank would cut stock ({:.3f} mm)".format(worst_shank))
        X, Y = np.meshgrid(h.xs(), h.ys())
        inside = (X >= 30) & (X <= 70) & (Y >= 30) & (Y <= 70)
        dist = np.minimum(np.minimum(X - 30, 70 - X), np.minimum(Y - 30, 70 - Y))
        ideal = -np.minimum(dist, 8.0)                           # 90 deg V walls, flat floor at 8 mm
        err = h.z - ideal
        band = inside & (dist > 2 * cell)
        self.assertGreater(int(band.sum()), 1000)
        gouge = float(-err[band].min())                            # cut deeper than the wall plane
        self.assertLess(gouge, 1.2 * cell, "gouged past the wall plane")
        # the floor's four corners keep the end mill's radius (the V-bit cannot reach into a square floor corner);
        # the creases between two walls scallop slightly between passes (a round cone cannot cut a sharp edge)
        corner = np.zeros(X.shape, dtype=bool)
        for cx in (38.0, 62.0):
            for cy in (38.0, 62.0):
                corner |= np.hypot(X - cx, Y - cy) < 2.0
        du = np.minimum(X - 30, 70 - X)
        dv = np.minimum(Y - 30, 70 - Y)
        crease = np.abs(du - dv) < 1.0
        walls = band & ~corner & ~crease
        self.assertGreater(int(walls.sum()), 1000)
        self.assertLess(float(err[walls].max()), 1.2 * cell, "wall not carved to the bit's angle")
        self.assertLess(float(err[band & crease & ~corner].max()), 0.4, "crease scallop deeper than 0.4 mm")
        self.assertLess(float(err[band & corner].max()), 1.0)
        floor = h.z[inside & (dist > 8.0 + 3 * cell)]
        self.assertAlmostEqual(float(floor.mean()), -8.0, delta=0.02)
        self.assertGreaterEqual(float(floor.min()), -8.0 - 0.02)
        # nothing outside the shape is touched
        outside = (X < 30 - 2 * cell) | (X > 70 + 2 * cell) | (Y < 30 - 2 * cell) | (Y > 70 + 2 * cell)
        self.assertEqual(float(h.z[outside].min()), 0.0)
        # the wall really is on the bit's angle all the way down: depth grows 1:1 with the distance from the edge
        for d in (1.0, 2.0, 4.0, 6.0, 7.5):
            self.assertAlmostEqual(h.z_at(30 + d, 50), -d, delta=2 * cell)
            self.assertAlmostEqual(h.z_at(50, 70 - d), -d, delta=2 * cell)

    def test_joshua_case_passes(self):
        """4 in square, #301, 0.5 in deep, 0.039 in stepdown, #201 clearing, finishing pass."""
        import vcarve
        sq = self._rect_sketch(0, 0, 101.6, 101.6)
        ops, info = vcarve.build(self.job, [sq], {"use_max_depth": True, "max_depth": 12.7, "clear_flats": True,
                                                  "flat_tool": "201", "wall_stepdown": 0.039 * 25.4,
                                                  "finishing_pass": True})
        self.assertEqual(info["wall_passes"], 13)
        walls = ops[-1]
        self.assertAlmostEqual(-self._zmin([walls]), 12.7, 6)
        self.assertAlmostEqual(-self._zmin(ops), 12.7, 6)
        self.assertEqual(sum(1 for line in walls.Gcode if line.startswith("G1 Z-12.7000")), 2)
        self.assertEqual(info["terraces"], len(ops) - 3)
        for op in ops:
            self.assertGreater(len(op.Path.Commands), 5, op.Label)

    def test_narrow_features_keep_natural_depth(self):
        import vcarve
        strip = self._rect_sketch(5, 5, 25, 9, "Strip")           # 4 mm wide: natural depth 1.875 mm
        big = self._rect_sketch(40, 40, 90, 90, "Big")
        ops, info = vcarve.build(self.job, [strip, big], dict(self.DEEP))
        self.assertTrue(info["stepped_walls"])
        pts = [p for op in ops for p in _cut_points(op)
               if p[0] < 30 and p[1] < 30]                          # the strip is the only thing here
        self.assertTrue(pts)
        self.assertAlmostEqual(min(p[2] for p in pts), -(2.0 - 0.125), delta=0.05)
        # a feature narrower than the cone is never stepped
        _sq, ops2, info2 = self._build(rect=(30, 30, 36, 70), max_depth=8.0)
        self.assertFalse(info2["stepped_walls"])
        self.assertEqual(len(ops2), 1)
        self.assertAlmostEqual(self._zmin(ops2), -(3.0 - 0.125), delta=0.05)

    def test_remembered_settings_and_legacy_values(self):
        import json
        import vcarve
        try:
            vcarve.save_last({"vbit": "301", "use_max_depth": True, "max_depth": 12.7, "stepped_walls": False})
            self.assertFalse(vcarve.load_last()["stepped_walls"])
            vcarve.save_last({"max_depth": 12.7})
            self.assertTrue(vcarve.load_last()["stepped_walls"])
            # a value saved by an older version has no key: it comes back on
            legacy = {k: v for k, v in vcarve.DEFAULTS.items() if k not in ("stepped_walls", "feed", "plunge")}
            App.ParamGet(vcarve.PARAM_PATH).SetString(vcarve.PARAM_KEY, json.dumps(legacy))
            self.assertTrue(vcarve.load_last()["stepped_walls"])
        finally:
            vcarve.clear_last()

    def test_rebuild_with_stepped_option_changes(self):
        import vcarve
        _sq, ops, info = self._build()
        old_id = vcarve.read_tag(ops[0])["id"]
        n_objects = len(self.doc.Objects)
        settings = dict(vcarve.read_tag(ops[-1])["settings"], stepped_walls=False)
        new_ops, new_info = vcarve.rebuild(self.job, ops[-1], settings)
        self.assertEqual(vcarve.group_ops(self.job, old_id), [])
        self.assertFalse(new_info["stepped_walls"])
        self.assertEqual(len(new_ops), 3)
        self.assertLess(len(self.doc.Objects), n_objects)           # the terrace ops and helpers are gone
        self.assertEqual(len(self.job.Operations.Group), 3)
        settings = dict(vcarve.read_tag(new_ops[-1])["settings"], stepped_walls=True)
        again, info3 = vcarve.rebuild(self.job, new_ops[-1], settings)
        self.assertEqual(len(again), info3["terraces"] + 3)
        self.assertEqual(len(self.job.Operations.Group), len(again))


def run_tests():
    """Run all integration tests."""
    if not FREECAD_AVAILABLE:
        print("\n" + "="*70)
        print("INTEGRATION TESTS SKIPPED - FreeCAD not available")
        print("="*70)
        print("\nTo run these tests:")
        print("1. Install FreeCAD 1.1+")
        print("2. Run with: FreeCADCmd tests/test_integration_freecad.py")
        print("3. Or: python3 tests/test_integration_freecad.py (if FreeCAD in PYTHONPATH)")
        print("="*70 + "\n")
        return 0

    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    # Add all test classes
    suite.addTests(loader.loadTestsFromTestCase(TestJobCreation))
    suite.addTests(loader.loadTestsFromTestCase(TestProfileOperation))
    suite.addTests(loader.loadTestsFromTestCase(TestPocketOperation))
    suite.addTests(loader.loadTestsFromTestCase(TestToolController))
    suite.addTests(loader.loadTestsFromTestCase(TestPostProcessor))
    suite.addTests(loader.loadTestsFromTestCase(TestImperialUnits))
    # New operation tests
    suite.addTests(loader.loadTestsFromTestCase(TestDrillingOperation))
    suite.addTests(loader.loadTestsFromTestCase(TestVCarveOperation))
    suite.addTests(loader.loadTestsFromTestCase(TestFeedsSpeeds))
    suite.addTests(loader.loadTestsFromTestCase(TestContourOffset))
    suite.addTests(loader.loadTestsFromTestCase(TestAdvancedOps))
    suite.addTests(loader.loadTestsFromTestCase(TestRelief))
    suite.addTests(loader.loadTestsFromTestCase(TestVCarveWizard))
    suite.addTests(loader.loadTestsFromTestCase(TestVCarveSteppedWalls))
    suite.addTests(loader.loadTestsFromTestCase(TestPostSettings))
    suite.addTests(loader.loadTestsFromTestCase(TestSimulationFromJob))
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import test_tiling
    suite.addTests(loader.loadTestsFromModule(test_tiling))
    import test_simulation
    suite.addTests(loader.loadTestsFromModule(test_simulation))
    import test_post_template
    suite.addTests(loader.loadTestsFromModule(test_post_template))
    import test_collisions
    suite.addTests(loader.loadTestsFromModule(test_collisions))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)

    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    # When run under FreeCADCmd, actually run the tests
    sys.exit(run_tests())
