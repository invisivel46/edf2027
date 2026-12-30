"""Read indexed EDF map meshes and their first diffuse texture."""
import math
import struct
from dxm import _text, _u32, dxb_entries
from sgsl import decode


def meshes(data):
    def words(at, count):
        return struct.unpack_from(f"<{count}I", data, at)

    def records(start, count, stride):
        if count > 100000 or start + count * stride > len(data):
            raise ValueError("Invalid DXM table")
        return range(start, start + count * stride, stride)

    if data[:4] != b"DXM\0":
        raise ValueError("Invalid DXM")
    materials, table = words(8, 2)
    textures = {}
    for mat in records(table, materials, 28):
        name, _, _, count, offset = words(mat, 5)
        for param in records(mat + offset, count, 16):
            key, kind, _, rel = words(param, 4)
            if kind == 2 and data.startswith(b"m_DiffuseTexture", param + key):
                value = param + rel
                textures[mat + name] = _text(data, value + _u32(data, value)).casefold()
                break
    count, table = words(24, 2)
    for obj in records(table, count, 40):
        size, rel = words(obj + 4, 2)
        for m in records(obj + rel, size, 44):
            name, _, n, layout, nv, vertices, stride, _, ni, indices, _ = words(m, 11)
            attrs = {usage: off for at in records(m + layout, n, 12)
                     for off, typ, usage in [words(at, 3)]
                     if (usage, typ) in ((0, 2), (1, 2), (4, 1))}
            if not nv or not ni or 0 not in attrs:
                continue
            if (ni % 3 or ni > 6000000 or nv > 2000000 or m + vertices + nv * stride > len(data)
                    or any(off + (8 if key == 4 else 12) > stride for key, off in attrs.items())):
                raise ValueError("Invalid DXM vertex data")
            ids = struct.unpack_from(f"<{ni}H", data, m + indices)
            if max(ids) >= nv:
                raise ValueError("Invalid DXM index")
            points = []
            for at in range(m + vertices, m + vertices + stride * nv, stride):
                x, y, z = struct.unpack_from("<3f", data, at + attrs[0])
                nx, ny, nz = struct.unpack_from("<3f", data, at + attrs[1]) if 1 in attrs else (0, 1, 0)
                u, v = struct.unpack_from("<2f", data, at + attrs[4]) if 4 in attrs else (0, 0)
                if not all(map(math.isfinite, (x, y, z, nx, ny, nz, u, v))):
                    raise ValueError("Invalid DXM coordinates")
                points.append((x, z, y, nx, nz, ny, u, 1 - v))
            yield points, ids, textures.get(m + name)


def resources(path):
    data = decode(path.read_bytes())
    return {e.name.casefold(): memoryview(data)[e.offset:e.offset + e.size]
            for e in dxb_entries(data) if e.kind.casefold() in ("texture", "model")}
