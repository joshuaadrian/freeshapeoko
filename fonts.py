"""
Installed-font discovery for Add Text.

Draft ShapeString needs a font *file* path, not a family name. This module
scans the usual system font folders, reads family + style from each file,
and returns a label-to-path list for the Add Text dropdown.

TrueType collections (.ttc): FreeCAD 1.1.4 ShapeString / Part.makeWireString
accept a .ttc path, but there is no face-index argument, so only the first
face of a collection can be carved. Later faces are scanned for names but
omitted from the usable list.

SPDX-License-Identifier: LGPL-2.1-or-later
"""

import json
import os
import struct
import sys

NAME_FAMILY = 1
NAME_STYLE = 2
NAME_FULL = 4
NAME_TYPO_FAMILY = 16
NAME_TYPO_STYLE = 17

# ShapeString has no face-index argument; only face 0 of a .ttc is usable.
SHAPESTRING_TTC_FACE_INDEX = 0

FONT_CANDIDATES = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/Library/Fonts/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
]

_CACHE = None


def font_directories():
    """Platform font folders that actually exist on this machine."""
    dirs = []
    if sys.platform == "darwin":
        dirs.extend([
            "/System/Library/Fonts",
            "/System/Library/Fonts/Supplemental",
            "/Library/Fonts",
            os.path.expanduser("~/Library/Fonts"),
        ])
    elif sys.platform == "win32":
        windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot") or "C:/Windows"
        dirs.append(os.path.join(windir, "Fonts"))
        local = os.environ.get("LOCALAPPDATA")
        if local:
            dirs.append(os.path.join(local, "Microsoft", "Windows", "Fonts"))
    else:
        home = os.path.expanduser("~")
        dirs.extend([
            "/usr/share/fonts",
            "/usr/local/share/fonts",
            os.path.join(home, ".fonts"),
            os.path.join(home, ".local", "share", "fonts"),
        ])
        xdg = os.environ.get("XDG_DATA_HOME")
        if xdg:
            dirs.append(os.path.join(xdg, "fonts"))
    seen = set()
    out = []
    for d in dirs:
        try:
            real = os.path.realpath(d)
        except OSError:
            continue
        if real in seen or not os.path.isdir(real):
            continue
        seen.add(real)
        out.append(real)
    return out


def iter_font_files():
    """Yield (realpath, extension) for .ttf / .otf / .ttc under the font folders."""
    seen = set()
    for root in font_directories():
        for dirpath, _names, filenames in os.walk(root):
            for name in filenames:
                ext = os.path.splitext(name)[1].lower()
                if ext not in (".ttf", ".otf", ".ttc"):
                    continue
                path = os.path.realpath(os.path.join(dirpath, name))
                if path in seen or not os.path.isfile(path):
                    continue
                seen.add(path)
                yield path, ext


def _decode_name(platform_id, encoding_id, data):
    if platform_id == 1:
        try:
            return data.decode("mac_roman")
        except Exception:
            return data.decode("latin-1", "replace")
    if len(data) % 2 == 1:
        data = data + b"\x00"
    try:
        return data.decode("utf-16-be")
    except Exception:
        return data.decode("utf-8", "replace")


def _pick_name(records, name_id):
    cands = [r for r in records if r[3] == name_id]
    if not cands:
        return ""

    def score(rec):
        plat, enc, lang = rec[0], rec[1], rec[2]
        if plat == 3 and enc == 1 and lang == 0x0409:
            return 4
        if plat == 3 and enc == 1:
            return 3
        if plat == 0:
            return 2
        if plat == 3:
            return 1
        return 0

    cands = sorted(cands, key=score, reverse=True)
    return (cands[0][4] or "").strip()


def _names_from_records(records):
    typo_fam = _pick_name(records, NAME_TYPO_FAMILY)
    typo_sty = _pick_name(records, NAME_TYPO_STYLE)
    fam = typo_fam or _pick_name(records, NAME_FAMILY)
    sty = typo_sty or _pick_name(records, NAME_STYLE) or "Regular"
    full = _pick_name(records, NAME_FULL)
    if typo_fam and typo_sty:
        label = typo_fam + " " + typo_sty
    elif fam and sty and sty.lower() not in ("regular", "normal", "book"):
        label = fam + " " + sty
    elif full:
        label = full
    else:
        label = fam or ""
    return {
        "family": fam or (full or label),
        "style": sty,
        "label": label,
        "full_name": full,
    }


def _find_table(fh, sfnt_offset, tag):
    fh.seek(sfnt_offset)
    header = fh.read(12)
    if len(header) < 12:
        return None
    _sfnt, num_tables = struct.unpack(">4sH", header[:6])
    tables = fh.read(16 * num_tables)
    if len(tables) < 16 * num_tables:
        return None
    for i in range(num_tables):
        ttag, _cs, offset, _length = struct.unpack(">4sIII", tables[i * 16:(i + 1) * 16])
        if ttag == tag:
            return offset
    return None


def _read_name_records(fh, table_offset):
    fh.seek(table_offset)
    header = fh.read(6)
    if len(header) < 6:
        return []
    _fmt, count, string_offset = struct.unpack(">HHH", header)
    raw = fh.read(12 * count)
    if len(raw) < 12 * count:
        return []
    strings_base = table_offset + string_offset
    records = []
    for i in range(count):
        plat, enc, lang, nid, length, off = struct.unpack(
            ">HHHHHH", raw[i * 12:(i + 1) * 12])
        fh.seek(strings_base + off)
        data = fh.read(length)
        if len(data) != length:
            continue
        records.append((plat, enc, lang, nid, _decode_name(plat, enc, data)))
    return records


def _collection_offsets(fh):
    magic = fh.read(4)
    if magic == b"ttcf":
        ver = fh.read(4)
        num_buf = fh.read(4)
        if len(ver) < 4 or len(num_buf) < 4:
            return []
        num = struct.unpack(">I", num_buf)[0]
        offbuf = fh.read(4 * num)
        if len(offbuf) < 4 * num:
            return []
        return list(struct.unpack(">" + "I" * num, offbuf))
    if magic in (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1"):
        return [0]
    return []


def _face_entry(path, idx, names, collection):
    info = dict(names)
    if not info.get("label"):
        label = os.path.splitext(os.path.basename(path))[0]
        if idx:
            label = label + " #" + str(idx)
        info["label"] = label
        if not info.get("family"):
            info["family"] = label
    info["path"] = path
    info["face_index"] = idx
    info["collection"] = bool(collection)
    return info


def faces_pure(path):
    """Read family/style from a TTF/OTF/TTC with a tiny name-table parser."""
    ext = os.path.splitext(path)[1].lower()
    faces = []
    with open(path, "rb") as fh:
        offsets = _collection_offsets(fh)
        for idx, off in enumerate(offsets):
            loc = _find_table(fh, off, b"name")
            if loc is None:
                continue
            names = _names_from_records(_read_name_records(fh, loc))
            faces.append(_face_entry(path, idx, names, ext == ".ttc" or len(offsets) > 1))
    return faces


def _fonttools_get_name(nametable, name_id):
    rec = (
        nametable.getName(name_id, 3, 1, 0x409)
        or nametable.getName(name_id, 3, 1)
        or nametable.getName(name_id, 0, 4)
        or nametable.getName(name_id, 0, 3)
        or nametable.getName(name_id, 1, 0)
    )
    return str(rec).strip() if rec is not None else ""


def faces_fonttools(path):
    """Read family/style using fontTools when it is importable."""
    from fontTools.ttLib import TTFont

    ext = os.path.splitext(path)[1].lower()
    fonts = []
    closer = None
    if ext == ".ttc":
        from fontTools.ttLib import TTCollection
        col = TTCollection(path, lazy=True)
        fonts = list(col.fonts)
        closer = col.close
    else:
        font = TTFont(path, lazy=True, fontNumber=0)
        fonts = [font]
        closer = font.close
    try:
        faces = []
        for idx, font in enumerate(fonts):
            nametable = font["name"]
            typo_fam = _fonttools_get_name(nametable, NAME_TYPO_FAMILY)
            typo_sty = _fonttools_get_name(nametable, NAME_TYPO_STYLE)
            fam = typo_fam or _fonttools_get_name(nametable, NAME_FAMILY)
            sty = typo_sty or _fonttools_get_name(nametable, NAME_STYLE) or "Regular"
            full = _fonttools_get_name(nametable, NAME_FULL)
            names = _names_from_records([
                (3, 1, 0x0409, NAME_TYPO_FAMILY, typo_fam),
                (3, 1, 0x0409, NAME_TYPO_STYLE, typo_sty),
                (3, 1, 0x0409, NAME_FAMILY, fam),
                (3, 1, 0x0409, NAME_STYLE, sty),
                (3, 1, 0x0409, NAME_FULL, full),
            ])
            faces.append(_face_entry(path, idx, names, ext == ".ttc" or len(fonts) > 1))
        return faces
    finally:
        if closer is not None:
            try:
                closer()
            except Exception:
                pass


def faces_in_file(path):
    """All faces in a font file. Prefers fontTools, falls back to the pure reader."""
    try:
        import fontTools  # noqa: F401
        return faces_fonttools(path)
    except Exception:
        try:
            return faces_pure(path)
        except Exception:
            return []


def usable_for_shapestring(face):
    """True if Draft ShapeString can use this face (no .ttc face index)."""
    if face.get("collection") or os.path.splitext(face.get("path", ""))[1].lower() == ".ttc":
        return int(face.get("face_index") or 0) == SHAPESTRING_TTC_FACE_INDEX
    return True


def _is_private_or_unusable(face):
    """Skip macOS private fonts ('.Name') and color/emoji faces ShapeString cannot carve."""
    name = os.path.basename(face.get("path") or "")
    family = face.get("family") or ""
    label = face.get("label") or ""
    if name.startswith(".") or family.startswith(".") or label.startswith("."):
        return True
    blob = " ".join((name, family, label)).lower()
    for token in ("emoji", "lastresort", "apple color"):
        if token in blob:
            return True
    return False


def _unique_label(label, seen, path):
    if label not in seen:
        return label
    base = label
    alt = base + " (" + os.path.basename(path) + ")"
    if alt not in seen:
        return alt
    n = 2
    while True:
        alt = base + " (" + os.path.basename(path) + ", " + str(n) + ")"
        if alt not in seen:
            return alt
        n += 1


def _dir_signature():
    sig = []
    for d in font_directories():
        try:
            st = os.stat(d)
            sig.append({"path": d, "mtime": int(st.st_mtime)})
        except OSError:
            pass
    return sig


def _cache_path():
    try:
        import FreeCAD as App
        folder = os.path.join(App.getUserConfigDir(), "FreeShapeoko")
        if not os.path.isdir(folder):
            os.makedirs(folder)
        return os.path.join(folder, "font_cache.json")
    except Exception:
        return os.path.join(os.path.expanduser("~"), ".freeshapeoko_font_cache.json")


def _load_disk_cache():
    path = _cache_path()
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if data.get("signature") != _dir_signature():
        return None
    entries = data.get("fonts") or []
    if not entries:
        return None
    first = entries[0].get("path") or ""
    if first and not os.path.isfile(first):
        return None
    return entries


def _save_disk_cache(entries):
    path = _cache_path()
    try:
        payload = {"signature": _dir_signature(), "fonts": entries}
        tmp = path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump(payload, fh)
        os.replace(tmp, path)
    except OSError:
        pass


def scan_installed_fonts(refresh=False, include_unusable_ttc_faces=False):
    """
    Return a list of dicts: label, family, style, path, face_index, collection.

    By default only faces ShapeString can actually use are included (face 0 of
    each .ttc). Results are cached in memory and, when possible, on disk.
    """
    global _CACHE
    if include_unusable_ttc_faces:
        return _scan_all(include_unusable_ttc_faces=True)
    if _CACHE is not None and not refresh:
        return list(_CACHE)
    if not refresh:
        cached = _load_disk_cache()
        if cached is not None:
            _CACHE = cached
            return list(_CACHE)
    entries = _scan_all(include_unusable_ttc_faces=False)
    _CACHE = entries
    _save_disk_cache(entries)
    return list(entries)


def _scan_all(include_unusable_ttc_faces=False):
    entries = []
    seen = set()
    for path, _ext in iter_font_files():
        try:
            faces = faces_in_file(path)
        except Exception:
            continue
        for face in faces:
            if not include_unusable_ttc_faces and not usable_for_shapestring(face):
                continue
            if _is_private_or_unusable(face):
                continue
            label = _unique_label(face.get("label") or os.path.basename(path), seen, path)
            if label != face.get("label"):
                face = dict(face)
                face["label"] = label
            seen.add(label)
            entries.append(face)
    entries.sort(key=lambda e: (e.get("label") or "").lower())
    return entries


def clear_font_cache():
    global _CACHE
    _CACHE = None


def _is_arial_bold(face):
    family = (face.get("family") or "").lower()
    style = (face.get("style") or "").lower()
    label = (face.get("label") or "").lower()
    if family == "arial" and style == "bold":
        return True
    return label == "arial bold"


def last_font_file():
    try:
        from preferences_manager import get_preferences_manager
        return get_preferences_manager().get_last_font_file() or ""
    except Exception:
        return ""


def remember_font(path):
    if not path:
        return
    try:
        from preferences_manager import get_preferences_manager
        get_preferences_manager().set_last_font_file(path)
    except Exception:
        pass


def default_font_path():
    """Last-used font if it still exists, else Arial Bold, else a known candidate."""
    last = last_font_file()
    if last and os.path.isfile(last):
        return last
    try:
        fonts = scan_installed_fonts()
    except Exception:
        fonts = []
    for face in fonts:
        if _is_arial_bold(face) and os.path.isfile(face["path"]):
            return face["path"]
    for candidate in FONT_CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
    for face in fonts:
        if os.path.isfile(face["path"]):
            return face["path"]
    return ""


def entry_for_path(path, fonts=None):
    """Matching dropdown entry for a file path, or a synthetic one."""
    if not path:
        return None
    real = os.path.realpath(path) if os.path.isfile(path) else os.path.normpath(path)
    if fonts is None:
        try:
            fonts = scan_installed_fonts()
        except Exception:
            fonts = []
    for face in fonts:
        if os.path.realpath(face["path"]) == real:
            return face
    if not os.path.isfile(path):
        return None
    faces = faces_in_file(path)
    usable = [f for f in faces if usable_for_shapestring(f)]
    return usable[0] if usable else None
