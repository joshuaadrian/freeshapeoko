import FreeCAD as App
import Part
import Sketcher  # noqa: F401
import traceback
from Path.Main import Job as PathJob
from Path.Op import Profile, Pocket  # noqa: F401
from Path.Post.Processor import PostProcessorFactory
doc = App.newDocument("P")
box = doc.addObject("Part::Box", "Ph"); box.Length = 100; box.Width = 80; box.Height = 10
doc.recompute()
job = PathJob.Create("Job", [box])
job.PostProcessor = "freeshapeoko_grbl"; job.PostProcessorArgs = "--metric"
doc.recompute()
print("TCs", [t.Label for t in job.Tools.Group], "model", [m.Name for m in job.Model.Group])
sk = doc.addObject("Sketcher::SketchObject", "Sk")
sk.Placement = App.Placement(App.Vector(0, 0, 10), App.Rotation())
pts = [App.Vector(20, 20, 0), App.Vector(60, 20, 0), App.Vector(60, 50, 0), App.Vector(20, 50, 0)]
for i in range(4): sk.addGeometry(Part.LineSegment(pts[i], pts[(i+1) % 4]))
doc.recompute()
for label, base in [("noBase", None), ("sketch", [(sk, ())]), ("sketchEdges", [(sk, ("Edge1", "Edge2", "Edge3", "Edge4"))])]:
    try:
        op = Profile.Create("Prof_"+label, parentJob=job)
        if base is not None: op.Base = base
        op.ToolController = job.Tools.Group[0]
        op.FinalDepth = 5
        doc.recompute()
        print(label, "inOps", op in job.Operations.Group, "active", op.Active, "cmds", len(op.Path.Commands), "state", op.State)
    except Exception: traceback.print_exc()
pp = PostProcessorFactory.get_post_processor(job, "freeshapeoko_grbl")
g = pp.export()[0][1]
print("G1 lines:", sum(1 for l in g.splitlines() if l.startswith("G1")))
print("\n".join([l for l in g.splitlines() if l and not l.startswith(";")][:400]))
