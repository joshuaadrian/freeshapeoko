#!/usr/bin/env freecadcmd
"""
Full workflow integration test: Job -> Contour -> Tool -> G-code

Manual check, not part of the suite:  freecadcmd tests/manual_full_workflow.py

Tests the complete chain from our wizard code.
"""

import os
import sys

# Add repo to path (this file lives in tests/)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import FreeCAD as App
import Part

print("=" * 70)
print("FULL WORKFLOW TEST")
print("=" * 70)

# Step 1: Create document and job
print("\n1. Creating Job with Stock...")
doc = App.newDocument("FullWorkflowTest")

try:
    from Path.Main import Job as PathJob
    from Path.Main import Stock as PathStock
except ImportError:
    print("ERROR: Could not import Path.Main modules")
    sys.exit(1)

# Create placeholder
placeholder = doc.addObject("Part::Box", "Placeholder")
placeholder.Length = 100
placeholder.Width = 100
placeholder.Height = 10
doc.recompute()

# Create job
job = PathJob.Create("TestJob", [placeholder])
extent = App.Vector(100, 100, 10)
placement = App.Placement(App.Vector(0, 0, 0), App.Rotation())
job.Stock = PathStock.CreateBox(job, extent, placement)
job.PostProcessor = "freeshapeoko_grbl"
job.PostProcessorArgs = "--precision=4 --safe-z=10 --metric"
job.PostProcessorOutputFile = "/tmp/full_workflow_test.nc"
doc.recompute()

print(f"  ✓ Job created: {job.Label}")
print(f"  ✓ Stock: {job.Stock.Length.Value}x{job.Stock.Width.Value}x{job.Stock.Height.Value}")

# Step 2: Create a simple sketch
print("\n2. Creating sketch for profile...")
sketch = doc.addObject("Sketcher::SketchObject", "TestSketch")
sketch.addGeometry(Part.LineSegment(App.Vector(20, 20, 0), App.Vector(80, 20, 0)))
sketch.addGeometry(Part.LineSegment(App.Vector(80, 20, 0), App.Vector(80, 80, 0)))
sketch.addGeometry(Part.LineSegment(App.Vector(80, 80, 0), App.Vector(20, 80, 0)))
sketch.addGeometry(Part.LineSegment(App.Vector(20, 80, 0), App.Vector(20, 20, 0)))
doc.recompute()
print(f"  ✓ Sketch created: {sketch.Label}")

# Step 3: Create profile operation
print("\n3. Creating Profile operation...")
try:
    from Path.Op.Profile import Create as ProfileCreate
except ImportError:
    print("ERROR: Could not import Path.Op.Profile")
    sys.exit(1)

profile_op = ProfileCreate("TestProfile", obj=None, parentJob=job)
profile_op.Base = [(sketch, tuple())]
profile_op.Side = "Outside"
profile_op.FinalDepth = -5.0
profile_op.StepDown = 2.5

# Add to job explicitly
if hasattr(job, "Proxy") and hasattr(job.Proxy, "addOperation"):
    job.Proxy.addOperation(profile_op, before=None)
else:
    job.Operations.Group = job.Operations.Group + [profile_op]

doc.recompute()
print(f"  ✓ Profile operation created: {profile_op.Label}")
print(f"  ✓ Operation in job: {profile_op in job.Operations.Group}")
if hasattr(profile_op, "Path"):
    print(f"  ✓ Path commands: {len(profile_op.Path.Commands)}")

# Step 4: Create tool controller
print("\n4. Creating ToolController...")
try:
    from Path.Tool import Controller as PathToolController
except ImportError:
    print("ERROR: Could not import Path.Tool.Controller")
    sys.exit(1)

tc = PathToolController.Create(
    name="TC: 1/4 End Mill",
    tool=None,
    toolNumber=1
)
tc.SpindleSpeed = 18000
tc.HorizFeed = 1500
tc.VertFeed = 500

if hasattr(tc, "Tool") and tc.Tool:
    if hasattr(tc.Tool, "Diameter"):
        tc.Tool.Diameter = 6.35  # 1/4"

# Add to job
job.Tools.Group = job.Tools.Group + [tc]

# Assign to operation
profile_op.ToolController = tc

doc.recompute()
print(f"  ✓ ToolController created: {tc.Label}")
print(f"  ✓ Tool in job: {tc in job.Tools.Group}")
print(f"  ✓ Assigned to operation: {profile_op.ToolController == tc}")

# Step 5: Post-process
print("\n5. Post-processing G-code...")
try:
    from Path.Post.Processor import PostProcessorFactory
except ImportError:
    print("ERROR: Could not import Path.Post.Processor")
    sys.exit(1)

post_processor = PostProcessorFactory.get_post_processor(job, job.PostProcessor)
if not post_processor:
    print(f"ERROR: Could not get post-processor: {job.PostProcessor}")
    sys.exit(1)

post_data = post_processor.export()
print(f"  ✓ Post-processor export returned {len(post_data)} item(s)")

# Write G-code
output_file = job.PostProcessorOutputFile
with open(output_file, 'w') as f:
    for subpart, gcode in post_data:
        f.write(gcode)

print(f"  ✓ G-code written to: {output_file}")

# Step 6: Verify G-code
print("\n6. Verifying G-code content...")
with open(output_file, 'r') as f:
    gcode_content = f.read()

print(f"  File size: {len(gcode_content)} bytes")

checks = [
    ("G21 (metric)", "G21" in gcode_content),
    ("G20 (imperial)", "G20" in gcode_content),
    ("G90 (absolute)", "G90" in gcode_content),
    ("M2/M30 (end)", "M2" in gcode_content or "M30" in gcode_content),
    ("G0 (rapid)", "G0" in gcode_content or "G00" in gcode_content),
    ("G1 (feed)", "G1" in gcode_content or "G01" in gcode_content),
    ("No G43", "G43" not in gcode_content),
]

print()
all_passed = True
for check_name, check_result in checks:
    status = "✓" if check_result else "✗"
    print(f"  {status} {check_name}")
    if not check_result and "No G43" not in check_name:
        all_passed = False

# Show first 30 lines of G-code
print("\nFirst 30 lines of G-code:")
print("-" * 70)
for i, line in enumerate(gcode_content.split('\n')[:30], 1):
    print(f"{i:3}: {line}")
print("-" * 70)

# Clean up
App.closeDocument(doc.Name)

print("\n" + "=" * 70)
if all_passed:
    print("SUCCESS: Full workflow test passed!")
    print("=" * 70)
    sys.exit(0)
else:
    print("PARTIAL: Some checks failed (see above)")
    print("=" * 70)
    sys.exit(1)
