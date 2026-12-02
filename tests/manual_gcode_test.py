"""
Manual test script to investigate G-code generation.
Run with: freecadcmd manual_gcode_test.py

This creates a job with a simple closed rectangle sketch, adds a profile operation,
and posts the G-code to show what's actually being generated.
"""
import sys
sys.path.insert(0, '.')

import FreeCAD as App
import Part
import Sketcher
from Path.Main import Job as PathJob, Stock as PathStock
from Path.Op.Profile import Create as ProfileCreate
from Path.Tool import Controller as PathToolController
from Path.Post.Processor import PostProcessorFactory

print("=" * 70)
print("MANUAL G-CODE GENERATION TEST")
print("=" * 70)
print()

# Create document
doc = App.newDocument("ManualTest")

# Create job
print("1. Creating job...")
placeholder = doc.addObject("Part::Box", "Placeholder")
placeholder.Length = 100
placeholder.Width = 100
placeholder.Height = 10
doc.recompute()

job = PathJob.Create("TestJob", [placeholder])
extent = App.Vector(100, 100, 10)
placement = App.Placement(App.Vector(0, 0, 0), App.Rotation())
job.Stock = PathStock.CreateBox(job, extent, placement)
job.PostProcessor = "freeshapeoko_grbl"
job.PostProcessorArgs = "--precision=4 --safe-z=10"

print(f"   Job: {job.Label}")
print(f"   Stock: {job.Stock.Length}x{job.Stock.Width}x{job.Stock.Height}")
print()

# Create TWO tool controllers to test multi-TC scenario
print("2. Creating tool controllers...")
tc1 = PathToolController.Create("TC: 1/8\"", tool=None, toolNumber=1)
tc1.SpindleSpeed = 18000
tc1.HorizFeed = 1000
tc1.VertFeed = 300

tc2 = PathToolController.Create("TC: 1/4\"", tool=None, toolNumber=2)
tc2.SpindleSpeed = 18000
tc2.HorizFeed = 1500
tc2.VertFeed = 500

job.Tools.Group = job.Tools.Group + [tc1, tc2]
doc.recompute()

print(f"   TC1: {tc1.Label} - {tc1.SpindleSpeed} RPM, {tc1.HorizFeed} mm/min")
print(f"   TC2: {tc2.Label} - {tc2.SpindleSpeed} RPM, {tc2.HorizFeed} mm/min")
print(f"   Tools in job: {[t.Label for t in job.Tools.Group]}")
print()

# Create closed rectangle sketch
print("3. Creating closed rectangle sketch...")
sketch = doc.addObject("Sketcher::SketchObject", "Rectangle")
# Create closed rectangle - endpoints must connect
pts = [App.Vector(20, 20, 0), App.Vector(80, 20, 0), App.Vector(80, 80, 0), App.Vector(20, 80, 0)]
for i in range(4):
    sketch.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]))
doc.recompute()

print(f"   Sketch: {sketch.Label}")
print(f"   Geometry count: {len(sketch.Geometry)}")
print()

# Create profile operation with UserInput patch for 2+ TCs
print("4. Creating profile operation...")

# Workaround for PathUtils.findToolController bug with 2+ TCs
original_user_input = None
try:
    from PathScripts import PathUtils
    if hasattr(PathUtils, "UserInput"):
        original_user_input = PathUtils.UserInput
        
        # Create a mock UserInput that returns tc2
        class MockUserInput:
            @staticmethod
            def selectedToolController():
                return tc2
        
        PathUtils.UserInput = MockUserInput
        print("   Patched UserInput to return TC2")
except (ImportError, AttributeError) as e:
    print(f"   Could not patch UserInput: {e}")

try:
    profile_op = ProfileCreate("Profile", obj=None, parentJob=job)
    print(f"   Created: {profile_op.Label}")
except Exception as e:
    print(f"   ERROR creating profile: {e}")
    import traceback
    traceback.print_exc()
    profile_op = None
finally:
    # Restore original UserInput
    if original_user_input is not None:
        try:
            PathUtils.UserInput = original_user_input
            print("   Restored original UserInput")
        except:
            pass

if not profile_op:
    print("   FAILED to create profile operation")
    App.closeDocument("ManualTest")
    sys.exit(1)

# Use explicit edge names - empty tuple profiles the model, not the sketch
profile_op.Base = [(sketch, ("Edge1", "Edge2", "Edge3", "Edge4"))]
profile_op.FinalDepth = -5.0
profile_op.StepDown = 2.5
profile_op.Side = 'Outside'
profile_op.ToolController = tc2  # Use the 1/4" endmill

print(f"   Base: {profile_op.Base}")
print(f"   FinalDepth: {profile_op.FinalDepth}")
print(f"   StepDown: {profile_op.StepDown}")
print(f"   Side: {profile_op.Side}")
print(f"   ToolController: {profile_op.ToolController.Label if profile_op.ToolController else 'None'}")

# Add to job
if profile_op not in job.Operations.Group:
    if hasattr(job, "Proxy") and hasattr(job.Proxy, "addOperation"):
        job.Proxy.addOperation(profile_op, before=None)
        print("   Added via job.Proxy.addOperation")
    else:
        job.Operations.Group = job.Operations.Group + [profile_op]
        print("   Added directly to Operations.Group")

doc.recompute()
print()

# Check operation status
print("5. Operation status after recompute...")
print(f"   Operations in job: {[op.Label for op in job.Operations.Group]}")
print(f"   Profile in job: {profile_op in job.Operations.Group}")

if hasattr(profile_op, "Active"):
    print(f"   Profile Active: {profile_op.Active}")

if hasattr(profile_op, "Path"):
    print(f"   Profile Path Commands: {len(profile_op.Path.Commands)}")
    if len(profile_op.Path.Commands) > 0:
        print(f"   First 5 commands: {[cmd.Name for cmd in profile_op.Path.Commands[:5]]}")
else:
    print("   Profile has no Path attribute")

if hasattr(profile_op, "ToolController"):
    print(f"   Profile TC: {profile_op.ToolController.Label if profile_op.ToolController else 'None'}")
print()

# Post-process
print("6. Post-processing...")
try:
    post_processor = PostProcessorFactory.get_post_processor(job, job.PostProcessor)
    print(f"   Post-processor: {type(post_processor).__name__}")
    
    post_data = post_processor.export()
    print(f"   Export returned {len(post_data)} tuples")
    
    for i, (subpart, gcode) in enumerate(post_data):
        print(f"   [{i}] subpart={subpart}, gcode_len={len(gcode)} bytes")
    
    # Combine G-code
    full_gcode = ""
    for subpart, gcode in post_data:
        full_gcode += gcode
    
    print()
    print(f"7. Generated G-code ({len(full_gcode)} bytes):")
    print("=" * 70)
    print(full_gcode)
    print("=" * 70)
    print()
    
    # Analyze G-code
    print("8. G-code Analysis:")
    has_g20 = " G20" in full_gcode or "\nG20" in full_gcode
    has_g21 = " G21" in full_gcode or "\nG21" in full_gcode
    has_g0 = " G0 " in full_gcode or "\nG0 " in full_gcode or " G00" in full_gcode
    has_g1 = " G1 " in full_gcode or "\nG1 " in full_gcode or " G01" in full_gcode
    has_neg_z = "Z-" in full_gcode
    has_m6 = " M6" in full_gcode or "\nM6" in full_gcode
    has_m3 = " M3" in full_gcode or "\nM3" in full_gcode
    has_t = " T1" in full_gcode or " T2" in full_gcode
    has_s = " S" in full_gcode and any(c.isdigit() for c in full_gcode.split("S")[1][:6] if len(full_gcode.split("S")) > 1)
    has_f = " F" in full_gcode and any(c.isdigit() for c in full_gcode.split("F")[1][:6] if len(full_gcode.split("F")) > 1)
    
    print(f"   G20 (imperial): {has_g20}")
    print(f"   G21 (metric): {has_g21}")
    print(f"   G0 (rapid): {has_g0}")
    print(f"   G1 (feed): {has_g1}")
    print(f"   Negative Z: {has_neg_z}")
    print(f"   M6 (tool change): {has_m6}")
    print(f"   M3 (spindle on): {has_m3}")
    print(f"   T (tool number): {has_t}")
    print(f"   S (spindle speed): {has_s}")
    print(f"   F (feed rate): {has_f}")
    print()
    
    if has_g1 and has_neg_z:
        print("✓ G-code contains cutting moves!")
    else:
        print("✗ G-code missing cutting moves (G1 and/or negative Z)")
        
except Exception as e:
    print(f"   ERROR during post-processing: {e}")
    import traceback
    traceback.print_exc()

# Clean up
App.closeDocument("ManualTest")
print()
print("Test complete.")
