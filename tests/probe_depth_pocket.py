import FreeCAD as App
import Part
import Sketcher
from Path.Main import Job as PathJob, Stock as PathStock  # noqa: F401
from Path.Op import Profile, Pocket
doc = App.newDocument("P")
box = doc.addObject("Part::Box", "Ph"); box.Length = 100; box.Width = 80; box.Height = 10
box.Placement.Base = App.Vector(0, 0, -10)
doc.recompute()
job = PathJob.Create("Job", [box])
doc.recompute()
print("stock bb", job.Stock.Shape.BoundBox, "model bb", job.Model.Group[0].Shape.BoundBox)


def sketch(name, circle=False):
    sk = doc.addObject("Sketcher::SketchObject", name)
    if circle: sk.addGeometry(Part.Circle(App.Vector(50, 40, 0), App.Vector(0, 0, 1), 15))
    else:
        p = [App.Vector(20, 20, 0), App.Vector(60, 20, 0), App.Vector(60, 50, 0), App.Vector(20, 50, 0)]
        for i in range(4): sk.addGeometry(Part.LineSegment(p[i], p[(i+1) % 4]))
        for i in range(4): sk.addConstraint(Sketcher.Constraint("Coincident", i, 2, (i+1) % 4, 1))
    doc.recompute(); return sk


def run(mod, name, base, setdepth=True):
    try:
        op = mod.Create(name, parentJob=job)
        op.Base = base
        op.ToolController = job.Tools.Group[0]
        if setdepth:
            op.setExpression("StartDepth", None); op.setExpression("FinalDepth", None); op.setExpression("StepDown", None)
            op.StartDepth = 0; op.FinalDepth = -5; op.StepDown = 2
        doc.recompute()
        zs = sorted({round(c.Parameters["Z"], 2) for c in op.Path.Commands if "Z" in c.Parameters and c.Name in ("G1", "G2", "G3")})
        print(name, "start", op.StartDepth, "final", op.FinalDepth, "cmds", len(op.Path.Commands), "Zs", zs[:8])
    except Exception as e: print(name, "EXC", e)


r = sketch("R"); c = sketch("C", True)
print("exprs", [e for e in Profile.Create("tmp", parentJob=job).ExpressionEngine])
run(Profile, "ProfR_noexprclear", [(r, ("Edge1", "Edge2", "Edge3", "Edge4"))], setdepth=False)
run(Profile, "ProfR", [(r, ("Edge1", "Edge2", "Edge3", "Edge4"))])
run(Pocket, "PockR", [(r, ("Edge1", "Edge2", "Edge3", "Edge4"))])
run(Pocket, "PockR_noedges", [(r, ())])
run(Pocket, "PockC", [(c, ("Edge1",))])
from Path.Op import PocketShape
run(PocketShape, "PSR", [(r, ("Edge1", "Edge2", "Edge3", "Edge4"))])
run(PocketShape, "PSR_none", [(r, ())])
run(PocketShape, "PSC", [(c, ("Edge1",))])
f = doc.addObject("Part::Feature", "RF"); f.Shape = Part.Face(Part.Wire(r.Shape.Edges)); doc.recompute()
run(PocketShape, "PSFace", [(f, ("Face1",))])
run(Pocket, "P3Face", [(f, ("Face1",))])
