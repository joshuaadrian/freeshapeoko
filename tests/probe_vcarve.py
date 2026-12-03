import FreeCAD as App
import Part
import Sketcher  # noqa: F401
from Path.Tool.toolbit.models.base import ToolBit
from Path.Tool import Controller
from Path.Main import Job as PathJob
from Path.Op import Vcarve
doc = App.newDocument("V")
box = doc.addObject("Part::Box", "Ph"); box.Length = 100; box.Width = 80; box.Height = 10; box.Placement.Base = App.Vector(0, 0, -10); doc.recompute()
job = PathJob.Create("Job", [box]); doc.recompute()
for t in list(job.Tools.Group): job.Tools.removeObject(t); doc.removeObject(t.Name)
tb = ToolBit.from_dict({"name": "90V", "shape": "v-bit.fcstd", "parameter": {"Diameter": "12.7 mm", "CuttingEdgeAngle": "90 °", "TipDiameter": "0 mm", "Flutes": 2}, "attribute": {}})
tool = tb.attach_to_doc(doc=doc)
tc = Controller.Create("TC V", tool=tool, toolNumber=3); tc.SpindleSpeed = 18000; tc.HorizFeed = 1500; tc.VertFeed = 500
job.Proxy.addToolController(tc); doc.recompute()
print("tool", tool.CuttingEdgeAngle, tool.Diameter, "tcs", len(job.Tools.Group))
sk = doc.addObject("Sketcher::SketchObject", "S")
p = [App.Vector(20, 20, 0), App.Vector(60, 20, 0), App.Vector(60, 50, 0), App.Vector(20, 50, 0)]
for i in range(4): sk.addGeometry(Part.LineSegment(p[i], p[(i+1) % 4]))
doc.recompute()
f = doc.addObject("Part::Feature", "F"); f.Shape = Part.Face(Part.Wire(sk.Shape.Edges)); doc.recompute()
op = Vcarve.Create("VC", parentJob=job)
print("exprs", list(op.ExpressionEngine))
for e in ("StartDepth", "FinalDepth", "StepDown"):
    try: op.setExpression(e, None)
    except Exception: pass
op.Base = [(f, ("Face1",))]; op.ToolController = tc; op.StartDepth = 0; op.FinalDepth = -3
doc.recompute()
zs = [c.Parameters["Z"] for c in op.Path.Commands if "Z" in c.Parameters and c.Name == "G1"]
print("cmds", len(op.Path.Commands), "G1", len(zs), "minZ", min(zs) if zs else None)
