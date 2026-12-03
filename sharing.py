"""Share machine profiles, custom tools and post settings as one file (a "FreeShapeoko bundle").

Export writes a small JSON file you can mail, keep in a repo or copy to another computer; Import merges it:
profiles with a new name are added, a profile with a name you already have is skipped (or replaced with
*overwrite*), tools are matched by part number, and the post settings replace yours when ticked. Custom
tools live in ``<FreeCAD user config>/FreeShapeoko/user_tools.json`` and are added to the built-in
Carbide 3D library everywhere a bit is picked.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os
import time

FORMAT = "freeshapeoko-bundle"
VERSION = 1
EXTENSION = ".fsbundle"
TOOL_KEYS = ("part_number", "name", "type", "geometry")


def user_tools_path():
    import FreeCAD as App
    d = os.path.join(App.getUserConfigDir(), "FreeShapeoko")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "user_tools.json")


def load_user_tools(path=None):
    path = path or user_tools_path()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return [t for t in data.get("tools", []) if valid_tool(t)]
    except (OSError, ValueError):
        return []


def save_user_tools(tools, path=None):
    path = path or user_tools_path()
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"tools": list(tools)}, f, indent=2)


def valid_tool(t):
    try:
        return (isinstance(t, dict) and str(t.get("part_number", "")).strip() != "" and
                float(t["geometry"]["diameter"]) > 0 and str(t.get("type", "")) != "")
    except (KeyError, TypeError, ValueError):
        return False


def make_bundle(profiles=None, tools=None, post=None, note=""):
    b = {"format": FORMAT, "version": VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "note": note}
    if profiles is not None:
        b["profiles"] = profiles
    if tools is not None:
        b["tools"] = tools
    if post is not None:
        b["post_settings"] = post
    return b


def export_bundle(path, include_profiles=True, include_tools=True, include_post=True, manager=None,
                  tools=None, post=None, note=""):
    """Write a bundle. Returns {"profiles": n, "tools": n, "post": bool, "path": path}."""
    profiles = None
    if include_profiles:
        if manager is None:
            from machine_profiles import get_profile_manager
            manager = get_profile_manager()
        profiles = {name: p.to_dict() for name, p in manager.profiles.items()}
    if include_tools:
        tools = load_user_tools() if tools is None else tools
    else:
        tools = None
    if include_post:
        if post is None:
            import post_settings
            post = post_settings.load()
    else:
        post = None
    b = make_bundle(profiles, tools, post, note)
    if not path.lower().endswith((EXTENSION, ".json")):
        path += EXTENSION
    with open(path, "w", encoding="utf-8") as f:
        json.dump(b, f, indent=2, sort_keys=True)
    return {"profiles": len(profiles or {}), "tools": len(tools or []), "post": post is not None, "path": path}


def read_bundle(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("not a FreeShapeoko bundle")
    if int(data.get("version", 0)) > VERSION:
        raise ValueError("made by a newer FreeShapeoko (bundle version {})".format(data.get("version")))
    return data


def summary(data):
    parts = []
    if "profiles" in data:
        parts.append("{} machine profile(s): {}".format(len(data["profiles"]), ", ".join(sorted(data["profiles"]))))
    if "tools" in data:
        parts.append("{} custom tool(s)".format(len(data["tools"])))
    if "post_settings" in data:
        parts.append("post settings (sender {})".format(data["post_settings"].get("sender", "?")))
    return "; ".join(parts) or "nothing"


def merge_tools(mine, theirs, overwrite=False):
    """(merged list, added, updated, skipped) by part number."""
    by = {str(t["part_number"]): dict(t) for t in mine}
    added = updated = skipped = 0
    for t in theirs:
        if not valid_tool(t):
            skipped += 1
            continue
        k = str(t["part_number"])
        if k in by:
            if overwrite and by[k] != t:
                by[k] = dict(t)
                updated += 1
            else:
                skipped += 1
        else:
            by[k] = dict(t)
            added += 1
    return list(by.values()), added, updated, skipped


def import_bundle(path, include_profiles=True, include_tools=True, include_post=True, overwrite=False,
                  manager=None, tools_path=None, save_post=None):
    """Merge a bundle into this computer's settings. Returns a report dict."""
    data = read_bundle(path)
    rep = {"profiles_added": [], "profiles_replaced": [], "profiles_skipped": [], "tools_added": 0,
           "tools_updated": 0, "tools_skipped": 0, "post": False}
    if include_profiles and data.get("profiles"):
        from machine_profiles import MachineProfile
        if manager is None:
            from machine_profiles import get_profile_manager
            manager = get_profile_manager()
        for name, d in data["profiles"].items():
            try:
                prof = MachineProfile.from_dict(d)
            except Exception:
                rep["profiles_skipped"].append(name)
                continue
            if name in manager.profiles and not overwrite:
                rep["profiles_skipped"].append(name)
                continue
            (rep["profiles_replaced"] if name in manager.profiles else rep["profiles_added"]).append(name)
            manager.profiles[name] = prof
        manager.save()
    if include_tools and data.get("tools"):
        merged, a, u, s = merge_tools(load_user_tools(tools_path), data["tools"], overwrite)
        save_user_tools(merged, tools_path)
        rep.update(tools_added=a, tools_updated=u, tools_skipped=s)
    if include_post and isinstance(data.get("post_settings"), dict):
        import post_settings
        s = post_settings.normalized(data["post_settings"])
        (save_post or post_settings.save)(s)
        rep["post"] = True
    return rep


def describe_report(rep):
    out = []
    if rep["profiles_added"]:
        out.append("Added profiles: " + ", ".join(rep["profiles_added"]))
    if rep["profiles_replaced"]:
        out.append("Replaced profiles: " + ", ".join(rep["profiles_replaced"]))
    if rep["profiles_skipped"]:
        out.append("Kept your profiles (same name): " + ", ".join(rep["profiles_skipped"]))
    if rep["tools_added"] or rep["tools_updated"] or rep["tools_skipped"]:
        out.append("Tools: {} added, {} updated, {} skipped".format(rep["tools_added"], rep["tools_updated"],
                                                                    rep["tools_skipped"]))
    if rep["post"]:
        out.append("Post settings replaced")
    return "\n".join(out) or "Nothing was imported"
