"""Perspective editor sharing Map Lab's project, selection and undo history."""
import math
import queue
import threading
import time
from tkinter import messagebox

from direct.showbase.ShowBase import ShowBase
from direct.gui.OnscreenText import OnscreenText
from panda3d import core as p
from city_mesh import meshes, resources


def model_node(name, archive, textures):
    root = p.NodePath(name)
    for points, ids, texture in meshes(bytes(archive[name])):
        data = p.GeomVertexData(name, p.GeomVertexFormat.get_v3n3t2(), p.Geom.UH_static)
        data.set_num_rows(len(points))
        pos, norm, uv = (p.GeomVertexWriter(data, key) for key in ("vertex", "normal", "texcoord"))
        for x, z, y, nx, nz, ny, u, v in points:
            pos.add_data3(x, z, y)
            norm.add_data3(nx, nz, ny)
            uv.add_data2(u, v)
        triangles = p.GeomTriangles(p.Geom.UH_static)
        for i in range(0, len(ids), 3):
            triangles.add_vertices(ids[i], ids[i+1], ids[i+2])
        geom = p.Geom(data)
        geom.add_primitive(triangles)
        node = p.GeomNode(name)
        node.add_geom(geom)
        part = root.attach_new_node(node)
        if texture in archive and texture not in textures:
            tex = p.Texture(texture)
            if tex.read_dds(p.StringStream(bytes(archive[texture])), texture, False):
                tex.set_minfilter(p.SamplerState.FT_linear_mipmap_linear if tex.get_num_ram_mipmap_images() > 1
                                  else p.SamplerState.FT_linear)
                tex.set_magfilter(p.SamplerState.FT_linear)
                tex.set_anisotropic_degree(4)
                textures[texture] = tex
        if texture in textures:
            part.set_texture(textures[texture])
            part.set_transparency(p.TransparencyAttrib.M_binary)
        else:
            part.set_color(.62, .71, .76, 1)
    root.set_two_sided(True)
    return root


class CityView(ShowBase):
    def __init__(self, editor):
        p.load_prc_file_data("", "window-title Map Lab | City Studio\nwin-size 1280 800\naudio-library-name null\nsync-video false")
        super().__init__()
        self.disable_mouse()
        self.editor = editor
        self.source = editor.map_data
        self.closed = False
        self.drag = self.orbit = None
        self.dirty = True
        self.nodes = {}
        self.models = {}
        self.ground = p.CardMaker("Reference ground")
        self.ground.set_frame(-3000, 3000, -3000, 3000)
        floor = self.render.attach_new_node(self.ground.generate())
        floor.set_p(-90)
        floor.set_z(-2)
        floor.set_color(.18, .23, .24, 1)
        floor.set_collide_mask(p.BitMask32.all_off())
        self.center = p.Point3(0, 0, 0)
        self.distance, self.heading, self.pitch = 240, 30, -35
        self.focus()
        self.camLens.set_near_far(.4, 6500)
        self.camLens.set_fov(66)
        self.set_background_color(.46, .69, .85)
        for light, value in [(p.AmbientLight("sky"), .65), (p.DirectionalLight("sun"), .75)]:
            light.set_color((value, value, value, 1))
            path = self.render.attach_new_node(light)
            path.set_hpr(25, -55, 0)
            self.render.set_light(path)
        self.hud = OnscreenText(parent=self.a2dTopLeft, pos=(.05, -.08), align=p.TextNode.A_left,
                                scale=.044, fg=(.91, 1, 1, 1), bg=(.02, .08, .12, .88), mayChange=True)
        self.ray = p.CollisionRay()
        caster = p.CollisionNode("picker")
        caster.add_solid(self.ray)
        caster.set_from_collide_mask(p.GeomNode.get_default_collide_mask())
        caster.set_into_collide_mask(p.BitMask32.all_off())
        self.hits = p.CollisionHandlerQueue()
        self.traverser = p.CollisionTraverser()
        self.traverser.add_collider(self.camera.attach_new_node(caster), self.hits)
        self.accept("mouse1", self.pick)
        self.accept("mouse1-up", self.commit)
        self.accept("mouse3", self.start_orbit)
        self.accept("mouse3-up", lambda: setattr(self, "orbit", None))
        for key, factor in [("wheel_up", .83), ("wheel_down", 1.2)]:
            self.accept(key, self.zoom, [factor])
        for key, action in [("control-z", editor.undo_layout), ("control-y", editor.redo_layout),
                            ("control-s", editor.save), ("control-d", editor.duplicate_map_object),
                            ("delete", editor.delete), ("f", self.focus), ("escape", self.cancel)]:
            self.accept(key, self.action, [action])
        for key, axis, amount in [("q", 4, -15), ("e", 4, 15), ("page_up", 1, 1), ("page_down", 1, -1)]:
            self.accept(key, self.nudge, [axis, amount])
        self.loaded = queue.Queue()
        self.ready = False
        self.last = time.monotonic()
        path = editor.map_source.with_suffix(".xRes")
        names = set(s.casefold() for s in editor.map_models)

        def load():
            try:
                archive = resources(path)
                textures = {}
                for name in sorted(names):
                    if name in archive:
                        self.loaded.put((name, model_node(name, archive, textures)))
                self.loaded.put(None)
            except Exception as exc:
                self.loaded.put(exc)
        threading.Thread(target=load, daemon=True).start()
        editor.after(15, self.step)

    def userExit(self):
        self.closed = True

    def focus(self):
        i = self.editor.map_selected
        if i is not None:
            x, y, z = self.editor._map_position(i)
            self.center = p.Point3(x, z, y)
            self.distance = 85

    def action(self, callback):
        if self.ready and not self.drag:
            callback()
            self.dirty = True
        elif callback == self.cancel:
            self.cancel()

    def zoom(self, factor):
        self.distance = min(2600, max(3, self.distance * factor))

    def start_orbit(self):
        if self.mouseWatcherNode.has_mouse() and not self.drag:
            self.orbit = p.Point2(self.mouseWatcherNode.get_mouse())

    def refresh(self):
        ed = self.editor
        removed = set(ed.project.get("map_removed", []))
        clones = ed.project.get("map_clones", [])
        scales = {name: ed._model_scale(name) for name in self.models}
        old, self.nodes = self.nodes, {}
        for i in range(ed._map_total()):
            if i in removed:
                continue
            src = i if i < len(ed.map_instances) else clones[i-len(ed.map_instances)]["source_index"]
            name = ed.map_models[src].casefold()
            if name not in self.models:
                continue
            node = old.pop(i, None)
            if node and node.get_name() != name:
                node.remove_node()
                node = None
            if not node:
                node = self.render.attach_new_node(name)
                node.set_tag("object", str(i))
                self.models[name].instance_to(node)
            self.nodes[i] = node
            x, y, z, rx, ry, rz = ed._map_transform(i)
            node.set_pos(x, z, y)
            node.set_hpr(ry, -rx, -rz)
            sx, sy, sz = scales[name]
            node.set_scale(sx, sz, sy)
            if i == ed.map_selected:
                node.set_color_scale(.4, 1.7, 2, 1)
                node.show_tight_bounds()
            else:
                node.clear_color_scale()
                node.hide_bounds()
        for node in old.values():
            node.remove_node()
        self.dirty = False

    def plane(self, height):
        a, b = p.Point3(), p.Point3()
        self.camLens.extrude(self.mouseWatcherNode.get_mouse(), a, b)
        a, b = (self.render.get_relative_point(self.cam, point) for point in (a, b))
        if abs(b.z-a.z) > .001:
            return a + (b-a) * ((height-a.z)/(b.z-a.z))

    def pick(self, screen=None):
        if not self.ready or (screen is None and not self.mouseWatcherNode.has_mouse()) or self.orbit is not None:
            return
        self.ray.set_from_lens(self.camNode, screen if screen is not None else self.mouseWatcherNode.get_mouse())
        self.traverser.traverse(self.render)
        self.hits.sort_entries()
        for entry in self.hits.get_entries():
            node = entry.get_into_node_path().find_net_tag("object")
            if node.is_empty():
                continue
            i = int(node.get_tag("object"))
            self.editor._select_map(i)
            self.refresh()
            height = entry.get_surface_point(self.render).z
            start = entry.get_surface_point(self.render)
            if start is not None:
                self.drag = (i, node.get_pos(), height, start)
            break

    def cancel(self):
        self.drag = None
        self.dirty = True

    def commit(self):
        if self.drag:
            i, origin, _, _ = self.drag
            self.drag = None
            if i == self.editor.map_selected and self.nodes[i].get_pos() != origin:
                x, z, y = self.nodes[i].get_pos()
                self.editor.x_var.set(str(round(x, 4)))
                self.editor.z_var.set(str(round(z, 4)))
                self.editor.apply()
            self.dirty = True

    def nudge(self, axis, amount):
        ed = self.editor
        if self.ready and ed.map_selected is not None and not self.drag:
            field = ed.ry_var if axis == 4 else ed.y_var
            field.set(str(ed._map_transform(ed.map_selected)[axis] + amount))
            ed.apply()
            self.dirty = True

    def step(self):
        ed = self.editor
        try:
            self.taskMgr.step()
            if self.closed or ed.map_data is not self.source or ed.mode_var.get() != "Map objects":
                ed.city = None
                self.destroy()
                return
            while not self.loaded.empty():
                item = self.loaded.get_nowait()
                if isinstance(item, Exception):
                    raise item
                if item is None:
                    self.ready = True
                    break
                self.models[item[0]] = item[1]
            if self.drag and ed.map_selected != self.drag[0]:
                self.cancel()
            if self.ready and self.dirty and not self.drag:
                self.refresh()
            now = time.monotonic()
            dt, self.last = min(.08, now-self.last), now
            watch = self.mouseWatcherNode
            if watch.has_mouse():
                mouse = p.Point2(watch.get_mouse())
                if self.orbit is not None:
                    delta = mouse - self.orbit
                    self.heading -= delta.x * 100
                    self.pitch = max(-89, min(-3, self.pitch + delta.y * 80))
                    self.orbit = mouse
                if self.drag:
                    i, origin, height, start = self.drag
                    point = self.plane(height)
                    if point is not None:
                        pos = origin + (point-start)
                        if ed.snap_var.get() and (point-start).length() > .01:
                            pos.x, pos.y = round(pos.x/10)*10, round(pos.y/10)*10
                        if (point-start).length() > .01:
                            self.nodes[i].set_pos(pos.x, pos.y, origin.z)
                        else:
                            self.nodes[i].set_pos(origin)
                else:
                    down = lambda key: int(watch.is_button_down(p.KeyboardButton.ascii_key(key)))
                    dx, dy = down("d")-down("a"), down("w")-down("s")
                    angle = math.radians(self.heading)
                    c, s = math.cos(angle), math.sin(angle)
                    self.center += p.Vec3(dx*c-dy*s, dx*s+dy*c, 0) * (dt*self.distance*.68)
            self.camera.set_hpr(self.heading, self.pitch, 0)
            self.camera.set_pos(self.center - self.camera.get_quat().get_forward()*self.distance)
            i = ed.map_selected
            label = f"{len(self.nodes):,} objects   /   Select a mesh" if self.ready else f"Loading city models... {len(self.models)}"
            if i in self.nodes:
                node = self.nodes[i]
                x, z, y = node.get_pos()
                label = f"#{i}   {node.get_name()}   |   X {x:.1f}   Y {y:.1f}   Z {z:.1f}   |   {node.get_h():.0f} deg"
            self.hud.setText("  MAP LAB    /    " + label + "  \n  WASD pan    Right drag orbit    Wheel zoom    F focus  "
                             "\n  Drag move    Q/E rotate    PgUp/Dn height    Ctrl+D clone    Del remove  "
                             "\n  Ctrl+Z/Y undo/redo    Ctrl+S save project    Esc cancel drag  ")
            ed.after(12, self.step)
        except Exception as error:
            ed.city = None
            self.destroy()
            messagebox.showerror("City Studio", str(error), parent=ed)
