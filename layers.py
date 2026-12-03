"""Design layers (like Carbide Create's layers): named, colour-coded groups of shapes that can be shown, hidden
or locked. A layer is an App::DocumentObjectGroup marked with LAYER_PROP; its shapes are its Group.

- shown / hidden sets the shapes' Visibility (hidden shapes are not picked by the Select tool or the wizards'
  selection);
- locked shapes can't be picked or moved by the Select tool (select_move.is_design_object leaves them out) and
  are made unselectable in the 3D view;
- the colour is applied to the shapes' lines in the 3D view.
Headless (no GUI) the colour and selectability are kept on the layer and applied when the GUI is up.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

LAYER_PROP = "FreeShapeokoLayer"
GROUP = "FreeShapeoko Layer"
PALETTE = [(0.20, 0.36, 0.78), (0.85, 0.33, 0.10), (0.20, 0.63, 0.17), (0.58, 0.25, 0.68), (0.80, 0.12, 0.35),
           (0.10, 0.60, 0.65), (0.55, 0.45, 0.10), (0.35, 0.35, 0.35)]


def is_layer(obj):
    try:
        return obj.TypeId == "App::DocumentObjectGroup" and LAYER_PROP in obj.PropertiesList
    except Exception:
        return False


def layers(doc):
    return [o for o in doc.Objects if is_layer(o)] if doc is not None else []


def create_layer(doc, name="Layer", color=None):
    g = doc.addObject("App::DocumentObjectGroup", "Layer")
    g.Label = name
    g.addProperty("App::PropertyBool", LAYER_PROP, GROUP, "This group is a FreeShapeoko design layer")
    g.setEditorMode(LAYER_PROP, 2)
    g.addProperty("App::PropertyColor", "LayerColor", GROUP, "Line colour of the shapes on this layer")
    g.addProperty("App::PropertyBool", "LayerVisible", GROUP, "Show the shapes on this layer")
    g.addProperty("App::PropertyBool", "LayerLocked", GROUP, "Locked shapes can't be selected or moved")
    setattr(g, LAYER_PROP, True)
    g.LayerColor = tuple(color) if color else PALETTE[(len(layers(doc)) - 1) % len(PALETTE)]
    g.LayerVisible = True
    g.LayerLocked = False
    doc.recompute()
    return g


def layer_of(obj):
    try:
        parents = list(obj.InList)
    except Exception:
        return None
    for p in parents:
        if is_layer(p):
            return p
    return None


def is_locked(obj):
    lay = layer_of(obj)
    return bool(lay is not None and lay.LayerLocked)


def is_hidden(obj):
    lay = layer_of(obj)
    return bool(lay is not None and not lay.LayerVisible)


def members(layer):
    return list(layer.Group)


def move_to_layer(objs, layer):
    """Put the shapes on *layer* (taking them off any other layer); None takes them off all layers."""
    for o in objs:
        old = layer_of(o)
        if old is not None and old is not layer:
            old.Group = [m for m in old.Group if m is not o]
            _apply_one(o, None)
        if layer is not None and o not in layer.Group:
            layer.Group = layer.Group + [o]
    if layer is not None:
        apply(layer)
    return layer


def set_visible(layer, on):
    layer.LayerVisible = bool(on)
    apply(layer)


def set_locked(layer, on):
    layer.LayerLocked = bool(on)
    apply(layer)


def set_color(layer, color):
    layer.LayerColor = tuple(color)
    apply(layer)


def rename(layer, name):
    layer.Label = name


def delete_layer(layer):
    """Remove the layer; its shapes stay in the document (shown and unlocked)."""
    doc = layer.Document
    objs = list(layer.Group)
    layer.Group = []
    for o in objs:
        _apply_one(o, None)
    doc.removeObject(layer.Name)
    doc.recompute()
    return objs


def _color(layer):
    c = layer.LayerColor
    return (c[0], c[1], c[2])


def _apply_one(o, layer):
    """Visibility always; colour and selectability only when the object has a view provider."""
    visible = True if layer is None else bool(layer.LayerVisible)
    try:
        o.Visibility = visible
    except Exception:
        pass
    vo = getattr(o, "ViewObject", None)
    if vo is None:
        return
    for prop, val in (("Selectable", True if layer is None else not layer.LayerLocked),):
        if prop in vo.PropertiesList:
            try:
                setattr(vo, prop, val)
            except Exception:
                pass
    if layer is not None:
        for prop in ("LineColor", "PointColor"):
            if prop in vo.PropertiesList:
                try:
                    setattr(vo, prop, _color(layer))
                except Exception:
                    pass


def apply(layer):
    for o in layer.Group:
        _apply_one(o, layer)
    try:
        layer.Visibility = bool(layer.LayerVisible)
    except Exception:
        pass


def apply_all(doc):
    for lay in layers(doc):
        apply(lay)


def summary(doc):
    """[(label, n shapes, visible, locked)] for the layers panel and the setup sheet."""
    return [(lay.Label, len(lay.Group), bool(lay.LayerVisible), bool(lay.LayerLocked)) for lay in layers(doc)]


def unlayered(doc, job=None):
    """Drawn shapes (hidden ones too) that are on no layer."""
    import select_move
    return [o for o in doc.Objects if layer_of(o) is None and
            select_move.is_design_object(o, job, include_hidden=True, include_locked=True)]
