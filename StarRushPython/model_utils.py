"""3D model normalization, skeletal GLTF Actor loader (with Toad eye/mouth fix), and lighting helpers."""

from __future__ import annotations

from typing import Any
from ursina import Entity, DirectionalLight, AmbientLight, color, Vec3, scene
import math
import random
from panda3d.core import (
    LPoint3f,
    TextureStage,
    TexMatrixAttrib,
    TransformState,
    TransparencyAttrib,
    CullFaceAttrib,
    MaterialAttrib,
    TextureAttrib,
    GeomNode,
)

# Toad sprite-sheet expression indices (pc09_eyelid: 8 slots, pc09_mouth: 4 slots)
TOAD_EYE_OPEN = 0
TOAD_EYE_HALF_BLINK = 1
TOAD_EYE_CLOSED = 2
TOAD_EYE_HAPPY = 3
TOAD_EYE_ANGRY = 4
TOAD_EYE_SAD_CLOSED = 5
TOAD_EYE_SAD_OPEN = 6

TOAD_MOUTH_SMILE = 0
TOAD_MOUTH_OPEN = 1
TOAD_MOUTH_FROWN = 2

# Global animation speed multiplier (0.80 = 20% slower across all animations)
ANIM_SPEED_SCALE = 0.80


def fit_glb_to_size(entity: Entity, target_size: tuple[float, float, float]) -> None:
    """Scale a loaded GLB Entity so its actual bounding box matches target_size (x, y, z)."""
    tw, th, td = target_size
    try:
        min_pt = LPoint3f()
        max_pt = LPoint3f()
        ok = entity.calcTightBounds(min_pt, max_pt)
        if not ok:
            return
        sx = max(0.0001, max_pt.x - min_pt.x)
        sy = max(0.0001, max_pt.y - min_pt.y)
        sz = max(0.0001, max_pt.z - min_pt.z)
        if th < 0.05:
            scale_xz = max(tw / sx, td / sz)
            entity.scale = Vec3(scale_xz, scale_xz, scale_xz)
        else:
            entity.scale = Vec3(tw / sx, th / sy, td / sz)
    except Exception:
        entity.scale = Vec3(1, 1, 1)


def _inspect_state_for_face(state: Any) -> tuple[str, str, list[Any], list[tuple[int, int]]]:
    mat_name = ""
    tex_name = ""
    stages: list[Any] = []
    tex_sizes: list[tuple[int, int]] = []
    if state is None:
        return mat_name, tex_name, stages, tex_sizes
    try:
        mat_attrib = state.getAttrib(MaterialAttrib.getClassType())
        if mat_attrib is not None and mat_attrib.getMaterial() is not None:
            mat_name = (mat_attrib.getMaterial().getName() or "").lower()
    except Exception:
        pass
    try:
        tex_attrib = state.getAttrib(TextureAttrib.getClassType())
        if tex_attrib is not None:
            # Panda3D TextureAttrib: iterate on_stages safely (no getNumOnTextures assumption)
            try:
                on_stages = list(tex_attrib.getOnStages())
            except Exception:
                on_stages = []
            if not on_stages:
                try:
                    n = tex_attrib.getNumOnStages()
                    on_stages = [tex_attrib.getOnStage(i) for i in range(n)]
                except Exception:
                    on_stages = []
            for st in on_stages:
                if st is None:
                    continue
                stages.append(st)
                try:
                    tex = tex_attrib.getOnTexture(st)
                except Exception:
                    tex = None
                if tex is not None:
                    try:
                        tex_name += (tex.getName() or "").lower() + " "
                    except Exception:
                        pass
                    try:
                        xs, ys = int(tex.getXSize()), int(tex.getYSize())
                        if xs > 0 and ys > 0:
                            tex_sizes.append((xs, ys))
                    except Exception:
                        pass
    except Exception:
        pass
    return mat_name, tex_name, stages, tex_sizes


def _log_face_diag(msg: str) -> None:
    try:
        import os
        log_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "face_debug.log")
        with open(log_p, "a", encoding="utf-8") as lf:
            lf.write(msg + "\n")
    except Exception:
        pass


def _fix_toad_face_materials(actor: Any) -> tuple[list[tuple[Any, GeomNode, int, list[Any]]], list[tuple[Any, GeomNode, int, list[Any]]]]:
    """Ensure Toad's cutout eye mesh renders cleanly with binary alpha + double-sided culling,
    and collect eye/mouth (NodePath, GeomNode, geom_idx, stages) entries for runtime face swapping.

    Matches by name/material/texture first AND by exact Toad sprite-sheet texture dimensions:
      - eyes  (pc09_eyelid): 512 x 64 (8:1 aspect)
      - mouth (pc09_mouth):  256 x 64 (4:1 aspect)
    """
    eye_geoms: list[tuple[Any, GeomNode, int, list[Any]]] = []
    mouth_geoms: list[tuple[Any, GeomNode, int, list[Any]]] = []
    try:
        nps = list(actor.findAllMatches("**/+GeomNode"))
        for np in nps:
            gnode = np.node()
            if not isinstance(gnode, GeomNode):
                continue

            np_name = (np.getName() or "").lower()
            parent_name = ""
            try:
                p = np.getParent()
                if not p.isEmpty():
                    parent_name = (p.getName() or "").lower()
            except Exception:
                pass
            np_mat, np_tex, np_stages, np_sizes = _inspect_state_for_face(np.getState())

            for gi in range(gnode.getNumGeoms()):
                state = gnode.getGeomState(gi)
                g_mat, g_tex, g_stages, g_sizes = _inspect_state_for_face(state)
                mat_name = g_mat or np_mat
                tex_name = (g_tex + " " + np_tex).strip()
                stages = g_stages if g_stages else (np_stages if np_stages else [TextureStage.getDefault()])
                sizes = g_sizes if g_sizes else np_sizes
                names_blob = f"{np_name} {parent_name} {mat_name} {tex_name}"

                is_eye = (
                    ("uv1" in names_blob)
                    or ("eyelid" in names_blob)
                    or ("eye" in names_blob)
                    or ("kinopio_m4.001" in names_blob)
                    or any(w == 512 and h == 64 for (w, h) in sizes)
                )
                is_mouth = (not is_eye) and (
                    ("uv0" in names_blob)
                    or ("mouth" in names_blob)
                    or (np_name == "kinopio_m4")
                    or (parent_name == "kinopio_m4")
                    or any(w == 256 and h == 64 for (w, h) in sizes)
                )
                if is_eye:
                    new_state = state.addAttrib(
                        TransparencyAttrib.make(TransparencyAttrib.MBinary), 10
                    )
                    new_state = new_state.addAttrib(
                        CullFaceAttrib.make(CullFaceAttrib.MCullNone), 10
                    )
                    gnode.setGeomState(gi, new_state)
                    eye_geoms.append((np, gnode, gi, stages))
                elif is_mouth:
                    mouth_geoms.append((np, gnode, gi, stages))
    except Exception as exc:
        _log_face_diag(f"ERR _fix_toad_face_materials: {type(exc).__name__}: {exc}")
    return eye_geoms, mouth_geoms



def _get_solid_color_texture(r: float, g: float, b: float, a: float = 1.0) -> Any:
    """Return a cached 4x4 RGBA Panda3D Texture matching a linear/sRGB material color."""
    ri = max(0, min(255, int(round(r * 255.0))))
    gi = max(0, min(255, int(round(g * 255.0))))
    bi = max(0, min(255, int(round(b * 255.0))))
    ai = max(0, min(255, int(round(a * 255.0))))
    key = (ri, gi, bi, ai)
    cache = globals().setdefault("_SOLID_COLOR_TEX_CACHE", {})
    if key in cache:
        return cache[key]
    from panda3d.core import PNMImage, Texture
    pnm = PNMImage(4, 4, 4)
    pnm.fill(ri / 255.0, gi / 255.0, bi / 255.0)
    pnm.alphaFill(ai / 255.0)
    tex = Texture(f"solid_{ri}_{gi}_{bi}_{ai}")
    tex.load(pnm)
    try:
        tex.setFormat(Texture.F_srgb_alpha)
    except Exception:
        pass
    cache[key] = tex
    return tex


def _bind_material_color_textures(actor: Any) -> int:
    """For untextured GLB geoms that carry a Material color (e.g. VoidClassic.glb),
    bind a matching solid-color Texture on TextureStage.getDefault() so our custom
    GLSL 130 lighting shader displays the intended material colors instead of white.
    """
    bound = 0
    if actor is None:
        return bound
    try:
        for np in list(actor.findAllMatches("**/+GeomNode")):
            gnode = np.node()
            if not isinstance(gnode, GeomNode):
                continue
            np_state = np.getState()
            for gi in range(gnode.getNumGeoms()):
                state = gnode.getGeomState(gi)
                if state is None:
                    continue
                # Skip geoms that already have an active texture on any stage
                has_tex = False
                ta = state.getAttrib(TextureAttrib.getClassType())
                if ta is None and np_state is not None:
                    ta = np_state.getAttrib(TextureAttrib.getClassType())
                if ta is not None:
                    try:
                        stages = list(ta.getOnStages())
                    except Exception:
                        stages = []
                    for st in stages:
                        if st is not None and ta.getOnTexture(st) is not None:
                            has_tex = True
                            break
                if has_tex:
                    continue
                ma = state.getAttrib(MaterialAttrib.getClassType())
                if ma is None and np_state is not None:
                    ma = np_state.getAttrib(MaterialAttrib.getClassType())
                if ma is None or ma.getMaterial() is None:
                    continue
                mat = ma.getMaterial()
                col = None
                for getter in ("getBaseColor", "getDiffuse"):
                    if hasattr(mat, getter):
                        try:
                            c = getattr(mat, getter)()
                            if c is not None:
                                col = (float(c[0]), float(c[1]), float(c[2]), float(c[3]))
                                break
                        except Exception:
                            pass
                if col is None:
                    continue
                tex = _get_solid_color_texture(*col)
                new_ta = TextureAttrib.make().addOnStage(TextureStage.getDefault(), tex)
                new_state = state.addAttrib(new_ta, 50)
                if col[3] < 0.999:
                    new_state = new_state.addAttrib(
                        TransparencyAttrib.make(TransparencyAttrib.MAlpha), 20
                    )
                gnode.setGeomState(gi, new_state)
                bound += 1
    except Exception:
        pass
    return bound


_ANIM_FALLBACK_ALIASES: dict[str, tuple[str, ...]] = {
    "idlerest": ("Idle", "Idle_Armature", "Beh"),
    "idle": ("IdleRest", "Idle_Armature", "Beh"),
    "beh": ("IdleRest", "Idle", "Idle_Armature"),
    "walking": ("Moving", "Moving_Armature", "Idle", "Idle_Armature", "Beh"),
    "moving": ("Walking", "Moving_Armature", "Idle", "Idle_Armature", "Beh"),
    "moving_armature": ("Moving", "Walking", "Beh"),
    "jump": ("ActionTeleport", "MilkSenseBody", "Idle", "Idle_Armature", "Beh"),
    "punch": ("ActionTeleport", "MilkSenseBody", "Jump", "Idle", "Idle_Armature", "Beh"),
    "airkick": ("ActionTeleport", "MilkSenseBody", "Jump", "Idle", "Idle_Armature", "Beh"),
    "getsattacked": ("Lose", "ActionTeleport", "MilkSenseBody", "Idle", "Idle_Armature", "Beh"),
    "lose": ("GetsAttacked", "IdleRest", "Idle", "Beh"),
    "winminigame": ("Win", "ActionTeleport", "MilkSenseBody", "Idle", "Idle_Armature", "Beh"),
    "win": ("WinMiniGame", "IdleRest", "Idle", "Beh"),
    "signhold": ("Idle", "Idle_Armature", "Beh"),
}
_MEH_BLOCKED_ANIMS = {"idleface", "milksense"}
_MEH_BLOCKED_MORPHS = ("EyesClosed", "NoseExposed", "AssRaise")


class AnimatedToad:
    """Wraps a GLTF skeletal model via Panda3D Actor so animations & face overlays render cleanly."""

    def __init__(
        self,
        model_path: str,
        position: tuple[float, float, float] = (0, 0, 0),
        target_height: float = 1.8,
        parent: Any = None,
    ) -> None:
        self.root = Entity(position=position, parent=scene if parent is None else parent)
        self.actor: Any = None
        self.current_anim: str = ""
        self._loop_subrange: list[Any] | None = None
        self._anims: set[str] = set()
        self._eye_geoms: list[tuple[Any, GeomNode, int, list[Any]]] = []
        self._mouth_geoms: list[tuple[Any, GeomNode, int, list[Any]]] = []
        self.current_eye: int = TOAD_EYE_OPEN
        self.current_mouth: int = TOAD_MOUTH_SMILE
        self._rendered_eye: int = -1
        self._rendered_mouth: int = -1
        self._blink_timer: float = random.uniform(2.0, 4.8)
        self._blink_phase: int = 0  # 0=open, 1=closing half, 2=closed, 3=opening half
        model_lower = (model_path or "").lower()
        self._model_path: str = str(model_path or '')
        self._is_meh: bool = "meh" in model_lower
        self._is_void: bool = "voidclassic" in model_lower or ("/void/" in model_lower)
        self._is_beh: bool = ("behp1.glb" in model_lower or "behp2.glb" in model_lower or "behp3.glb" in model_lower or "behp4.glb" in model_lower or "/characters/beh/" in model_lower)
        self._is_custom_char: bool = self._is_meh or self._is_void or self._is_beh
        self._meh_mouth_node: Any = None
        self._meh_eyes_node: Any = None
        self._meh_blocked_nodes: list[Any] = []
        self._meh_win_expr_active: bool = False
        self._meh_win_expr_t: float = 0.0
        self._meh_lose_anim_active: bool = False
        self._meh_lose_anim_t: float = 0.0
        self._meh_lose_base_yaw: float = 0.0
        self._meh_sliders: dict[str, list[Any]] = {}

        import os as _os
        base_dir = _os.path.dirname(_os.path.abspath(__file__))
        abs_model_path = model_path if _os.path.isabs(model_path) else _os.path.join(base_dir, model_path)

        loaded_with_actor = False
        try:
            from direct.actor.Actor import Actor
            from panda3d.core import Filename as _Filename
            try:
                self.actor = Actor(model_path)
            except Exception as _rel_exc:
                print(f"[AnimatedToad] Rel Actor load failed for {model_path}: {_rel_exc}; retrying abs path")
                self.actor = Actor(_Filename.fromOsSpecific(abs_model_path).getFullpath())
            self.actor.reparentTo(self.root)
            if not self._is_custom_char:
                self._eye_geoms, self._mouth_geoms = _fix_toad_face_materials(self.actor)
            _bind_material_color_textures(self.actor)
            raw_anims = set(self.actor.getAnimNames() or [])
            if self._is_meh:
                self._anims = {a for a in raw_anims if a.lower() not in _MEH_BLOCKED_ANIMS}
                self._lock_meh_shape_keys()
            else:
                self._anims = raw_anims
            min_pt = LPoint3f()
            max_pt = LPoint3f()
            if self.actor.calcTightBounds(min_pt, max_pt):
                raw_h = max(0.0, max_pt.z - min_pt.z)
                raw_y_h = max(0.0, max_pt.y - min_pt.y)
                h = max(0.05, max(raw_h, raw_y_h))
                s = max(0.005, min(20.0, target_height / h))
                if self._is_void:
                    s *= 1.28
                self.actor.setScale(s)
                bounds = self.actor.getTightBounds(self.root)
                if bounds:
                    self.actor.setY(self.actor.getY() - bounds[0].y)
                if self._is_meh:
                    self.actor.setY(self.actor.getY() - target_height * 0.24)
                if self._is_beh:
                    self.actor.setH(-90)
            loaded_with_actor = True
        except Exception as _exc:
            print(f"[AnimatedToad] Actor load failed for {model_path}: {type(_exc).__name__}: {_exc}")
            loaded_with_actor = False

        if not loaded_with_actor:
            fallback = None
            try:
                import builtins as _builtins
                from panda3d.core import Filename as _Filename
                if hasattr(_builtins, "loader") and _builtins.loader is not None:
                    np = _builtins.loader.loadModel(_Filename.fromOsSpecific(abs_model_path))
                    if np is not None and not np.isEmpty():
                        np.reparentTo(self.root)
                        fallback = np
                        min_pt = LPoint3f()
                        max_pt = LPoint3f()
                        if fallback.calcTightBounds(min_pt, max_pt):
                            raw_h = max(0.0, max_pt.z - min_pt.z)
                            raw_y_h = max(0.0, max_pt.y - min_pt.y)
                            h = max(0.05, max(raw_h, raw_y_h))
                            s = max(0.005, min(20.0, target_height / h))
                            if self._is_void:
                                s *= 1.28
                            fallback.setScale(s)
                            bounds = fallback.getTightBounds(self.root)
                            if bounds:
                                fallback.setY(fallback.getY() - bounds[0].y)
                            if self._is_meh:
                                fallback.setY(fallback.getY() - target_height * 0.24)
                            if self._is_beh:
                                fallback.setH(-90)
            except Exception as _fb_exc:
                print(f"[AnimatedToad] Panda3D fallback failed for {model_path}: {_fb_exc}")
            if fallback is None:
                fallback = Entity(parent=self.root, model=model_path)
                fit_glb_to_size(fallback, (target_height * 0.65, target_height, target_height * 0.65))
            if not self._is_custom_char:
                self._eye_geoms, self._mouth_geoms = _fix_toad_face_materials(fallback)
            _bind_material_color_textures(fallback)
            self.actor = fallback

        # One-time per-model diagnostic log for eye/mouth texture binding verification
        seen = globals().setdefault("_TOAD_FACE_LOGGED", set())
        if (not self._is_custom_char) and model_path not in seen:
            seen.add(model_path)
            try:
                import os
                log_p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "face_debug.log")
                with open(log_p, "a", encoding="utf-8") as lf:
                    lf.write(
                        f"{model_path}: eye_geoms={len(self._eye_geoms)} mouth_geoms={len(self._mouth_geoms)} "
                        f"tex_eye={self._load_face_tex('eye', 0) is not None} "
                        f"tex_mouth={self._load_face_tex('mouth', 0) is not None}\n"
                    )
                    if (len(self._eye_geoms) == 0 or len(self._mouth_geoms) == 0) and self.actor is not None:
                        for np in self.actor.findAllMatches("**/+GeomNode"):
                            gn = np.node()
                            for gi in range(gn.getNumGeoms()):
                                gm, gt, gs, gsz = _inspect_state_for_face(gn.getGeomState(gi))
                                lf.write(f"  node={np.getName()} gi={gi} mat={gm!r} tex={gt!r} sizes={gsz} stages={len(gs)}\n")
            except Exception:
                pass

    @property
    def x(self) -> float:
        return self.root.x

    @x.setter
    def x(self, val: float) -> None:
        self.root.x = val

    @property
    def y(self) -> float:
        return self.root.y

    @y.setter
    def y(self, val: float) -> None:
        self.root.y = val

    @property
    def z(self) -> float:
        return self.root.z

    @z.setter
    def z(self, val: float) -> None:
        self.root.z = val

    @property
    def rotation_y(self) -> float:
        return self.root.rotation_y

    @rotation_y.setter
    def rotation_y(self, val: float) -> None:
        self.root.rotation_y = val

    def _find_meh_morph_joint(self, target_name: str) -> Any:
        if self.actor is None:
            return None
        part_names: list[str] = ["modelRoot"]
        try:
            if hasattr(self.actor, "getPartNames"):
                for pn in (self.actor.getPartNames() or []):
                    if pn not in part_names:
                        part_names.append(pn)
        except Exception:
            pass
        for pn in part_names:
            try:
                jnp = self.actor.controlJoint(None, pn, target_name)
                if jnp is not None and not jnp.isEmpty():
                    return jnp
            except Exception:
                pass
        return None

    def _install_meh_vertex_sliders(self) -> None:
        """Replace/capture Panda3D GeomVertexData SliderTable entries with live UserVertexSliders
        so Meh.glb's morph targets (MouthClosed, EyesClosed, NoseExposed, AssRaise) always respond
        directly in real time regardless of panda3d-gltf slider/bundle naming.
        """
        if self.actor is None:
            return
        try:
            from panda3d.core import SliderTable, UserVertexSlider
        except Exception:
            return
        target_names = ("MouthClosed", "EyesClosed", "NoseExposed", "AssRaise")
        try:
            for gnp in self.actor.findAllMatches("**/+GeomNode"):
                gnode = gnp.node()
                for gi in range(gnode.getNumGeoms()):
                    geom = gnode.modifyGeom(gi)
                    vdata = geom.modifyVertexData()
                    st = vdata.getSliderTable()
                    if st is None or st.getNumSliders() == 0:
                        continue
                    new_st = SliderTable()
                    changed = False
                    for si in range(st.getNumSliders()):
                        sl = st.getSlider(si)
                        rows = st.getSliderRows(si)
                        raw_name = sl.getName() if hasattr(sl, "getName") else ""
                        sname = str(raw_name.getName()) if hasattr(raw_name, "getName") else str(raw_name)
                        matched = next((tn for tn in target_names if tn.lower() in sname.lower()), None)
                        if matched is not None:
                            us = UserVertexSlider(sname)
                            us.setSlider(0.0)
                            self._meh_sliders.setdefault(matched, []).append(us)
                            new_st.addSlider(us, rows)
                            changed = True
                        else:
                            new_st.addSlider(sl, rows)
                    if changed:
                        try:
                            vdata.setSliderTable(SliderTable.registerTable(new_st))
                        except Exception:
                            pass
            if self._meh_sliders:
                print(f"[MEH MORPH] Bound UserVertexSliders: { {k: len(v) for k, v in self._meh_sliders.items()} }")
            else:
                print("[MEH MORPH] No SliderTable morphs found on Meh GeomNodes.")
        except Exception as exc:
            print(f"[MEH MORPH] Slider install error: {exc}")

    def _set_meh_morph_weight(self, node: Any, target_name: str, weight: float) -> None:
        w = max(0.0, min(1.0, float(weight)))
        # Primary: direct UserVertexSlider morph weight (works across all Panda3D/gltf versions)
        sliders = self._meh_sliders.get(target_name)
        if sliders:
            for us in sliders:
                try:
                    us.setSlider(w)
                except Exception:
                    pass
        # Secondary: Actor controlJoint / CharacterSlider fallback
        if node is not None:
            try:
                if not node.isEmpty():
                    node.setPos(w, 0.0, 0.0)
                    node.setX(w)
            except Exception:
                pass
        if self.actor is not None:
            try:
                for char_np in self.actor.findAllMatches("**/+Character"):
                    char = char_np.node()
                    for b in range(char.getNumBundles()):
                        bundle = char.getBundle(b)
                        child = bundle.findChild(target_name)
                        if child is not None:
                            if hasattr(child, "setX"):
                                child.setX(w)
                            if hasattr(child, "setValue"):
                                child.setValue(w)
            except Exception:
                pass

    def _lock_meh_shape_keys(self) -> None:
        """For base Meh.glb: zero all 4 morph targets (exported with default_weights=[1,1,1,1])
        so his resting/base face isn't squished by active shape keys.
        MehWin.glb and MehLose.glb are pre-baked without morph targets and are untouched.
        """
        if self.actor is None:
            return
        mp_low = str(getattr(self, "_model_path", "") or "").lower()
        if "mehwin" in mp_low or "mehlose" in mp_low:
            return
        self._install_meh_vertex_sliders()
        for tname in ("MouthClosed", "EyesClosed", "NoseExposed", "AssRaise"):
            sliders = self._meh_sliders.get(tname)
            if sliders:
                for us in sliders:
                    try:
                        us.setSlider(0.0)
                    except Exception:
                        pass

    def _resolve_anim_name(self, anim_name: str) -> str:
        if not anim_name or not self._anims:
            return ""
        if anim_name in self._anims:
            return anim_name
        lower_map = {a.lower(): a for a in self._anims}
        low = anim_name.lower()
        if low in lower_map:
            return lower_map[low]
        for alias in _ANIM_FALLBACK_ALIASES.get(low, ()):
            if alias in self._anims:
                return alias
            alow = alias.lower()
            if alow in lower_map:
                return lower_map[alow]
        return ""

    def has_anim(self, anim_name: str) -> bool:
        if anim_name in self._anims:
            return True
        return anim_name.lower() in {a.lower() for a in self._anims}

    def play_anim(self, anim_name: str, loop: bool = True, speed: float = 1.0, force_restart: bool = False) -> None:
        if self.actor is None or not hasattr(self.actor, "getAnimNames"):
            return
        if not force_restart and self.current_anim == anim_name:
            return
        chosen = self._resolve_anim_name(anim_name)
        if not chosen:
            return
        self._loop_subrange = None
        eff_speed = float(speed) * ANIM_SPEED_SCALE
        try:
            self.actor.setPlayRate(eff_speed, chosen)
            if loop:
                self.actor.loop(chosen)
            else:
                self.actor.play(chosen)
            self.current_anim = anim_name
        except Exception:
            pass

    def play_anim_loop_from(self, anim_name: str, start_frac: float = 0.5, speed: float = 1.0) -> None:
        """Play anim from frame 0 to the end, then loop strictly from start_frac..end using direct pose()."""
        if self.actor is None or not hasattr(self.actor, "getAnimNames"):
            return
        chosen = self._resolve_anim_name(anim_name)
        if not chosen:
            return
        eff_speed = float(speed) * ANIM_SPEED_SCALE
        try:
            n_frames = int(self.actor.getNumFrames(chosen) or 0)
            dur = float(self.actor.getDuration(chosen) or 0.833)
            if n_frames <= 2 or dur <= 0.05:
                self.actor.setPlayRate(eff_speed, chosen)
                self.actor.loop(chosen)
                self._loop_subrange = None
            else:
                self.actor.stop(chosen)
                last_frame = n_frames - 1
                mid_t = max(0.0, min(dur - 0.02, dur * float(start_frac)))
                # State: [chosen, cur_t, dur, eff_speed, mid_t, last_frame]
                self._loop_subrange = [chosen, 0.0, dur, eff_speed, mid_t, last_frame]
                self.actor.pose(chosen, 0)
            self.current_anim = anim_name
        except Exception:
            pass

    def expose_joint(self, joint_name: str) -> Any:
        """Return a Panda3D NodePath attached to the named bone (for held props like Signpost)."""
        if self.actor is None or not hasattr(self.actor, "exposeJoint"):
            return None
        try:
            np = self.actor.exposeJoint(None, "modelRoot", joint_name)
            if np is not None and not np.isEmpty():
                return np
        except Exception:
            pass
        return None

    def play_anim_hold_end(self, anim_name: str, speed: float = 1.0) -> None:
        """Play an animation once from frame 0 to the end and hold cleanly on the final frame."""
        if self.actor is None or not hasattr(self.actor, "getAnimNames"):
            return
        chosen = self._resolve_anim_name(anim_name)
        if not chosen:
            return
        eff_speed = float(speed) * ANIM_SPEED_SCALE
        try:
            n_frames = int(self.actor.getNumFrames(chosen) or 0)
            dur = float(self.actor.getDuration(chosen) or 0.333)
            if n_frames <= 1 or dur <= 0.02:
                self.actor.pose(chosen, 0)
                self._loop_subrange = None
            else:
                self.actor.stop(chosen)
                last_frame = n_frames - 1
                # Hold at last_frame..last_frame using manual pose state (start_frac=1.0)
                self._loop_subrange = [chosen, 0.0, dur, eff_speed, dur, last_frame]
                self.actor.pose(chosen, 0)
            self.current_anim = anim_name
        except Exception:
            pass

    def set_meh_winner_expression(self, active: bool) -> None:
        """Enable animated happy closed-eyes + closed-mouth smile for Meh on results/victory screens."""
        if not self._is_meh:
            return
        self._meh_win_expr_active = bool(active)
        self._meh_win_expr_t = 0.0
        if active:
            self._meh_lose_anim_active = False
            self._set_meh_morph_weight(None, "NoseExposed", 0.0)
            self._set_meh_morph_weight(None, "AssRaise", 0.0)
        else:
            self._set_meh_morph_weight(self._meh_eyes_node, "EyesClosed", 0.0)

    def set_meh_last_place_anim(self, active: bool) -> None:
        """Enable goofy last-place animation for Meh: nose + ass poked out while spinning repeatedly."""
        if not self._is_meh:
            return
        self._meh_lose_anim_active = bool(active)
        self._meh_lose_anim_t = 0.0
        self._meh_lose_base_yaw = float(self.rotation_y)
        if active:
            self._meh_win_expr_active = False
            self._set_meh_morph_weight(self._meh_eyes_node, "EyesClosed", 0.0)
            self._set_meh_morph_weight(self._meh_mouth_node, "MouthClosed", 0.0)
        else:
            self._set_meh_morph_weight(None, "NoseExposed", 0.0)
            self._set_meh_morph_weight(None, "AssRaise", 0.0)

    def _update_meh_winner_expr(self, dt: float) -> None:
        if not self._is_meh or not self._meh_win_expr_active:
            return
        t = self._meh_win_expr_t + max(0.0, float(dt))
        self._meh_win_expr_t = t
        # Smoothly close both eyes and mouth to 1.0 (fully closed happy smile)
        eye_w = min(1.0, t / 0.22)
        ramp = min(1.0, t / 0.30)
        mouth_w = ramp * ramp * (3.0 - 2.0 * ramp)
        self._set_meh_morph_weight(None, "NoseExposed", 0.0)
        self._set_meh_morph_weight(None, "AssRaise", 0.0)
        self._set_meh_morph_weight(self._meh_eyes_node, "EyesClosed", eye_w)
        self._set_meh_morph_weight(self._meh_mouth_node, "MouthClosed", mouth_w)

    def _update_meh_last_place_anim(self, dt: float) -> None:
        if not self._is_meh or not self._meh_lose_anim_active:
            return
        t = self._meh_lose_anim_t + max(0.0, float(dt))
        self._meh_lose_anim_t = t
        ramp = min(1.0, t / 0.28)
        eased = ramp * ramp * (3.0 - 2.0 * ramp)
        self._set_meh_morph_weight(None, "NoseExposed", eased)
        self._set_meh_morph_weight(None, "AssRaise", eased)
        self._set_meh_morph_weight(self._meh_eyes_node, "EyesClosed", 0.0)
        self._set_meh_morph_weight(self._meh_mouth_node, "MouthClosed", 0.0)
        self.rotation_y = self._meh_lose_base_yaw + t * 280.0

    def update_anim_loop(self, dt: float = 0.0) -> None:
        """Advance manual pose()-driven sub-range loop (never touches frame 0 or bind pose after first pass)."""
        if self._meh_win_expr_active:
            self._update_meh_winner_expr(dt)
        elif self._meh_lose_anim_active:
            self._update_meh_last_place_anim(dt)
        if self._loop_subrange is None or self.actor is None:
            return
        try:
            chosen, cur_t, dur, eff_speed, mid_t, last_frame = self._loop_subrange
            cur_t += max(0.0, float(dt)) * eff_speed
            if cur_t >= dur:
                if mid_t >= dur - 1e-4:
                    cur_t = dur
                    self._loop_subrange = None
                    self.actor.pose(chosen, last_frame)
                    return
                span = max(0.01, dur - mid_t)
                cur_t = mid_t + ((cur_t - mid_t) % span)
            self._loop_subrange[1] = cur_t
            frame = min(last_frame, max(0, int(round((cur_t / dur) * last_frame))))
            self.actor.pose(chosen, frame)
        except Exception:
            self._loop_subrange = None

    def _load_face_tex(self, kind: str, idx: int) -> Any:
        key = (kind, int(idx))
        cache = globals().setdefault("_TOAD_FACE_TEX_CACHE", {})
        if key in cache and cache[key] is not None:
            return cache[key]
        import os
        base_dir = os.path.dirname(os.path.abspath(__file__))
        abs_path = os.path.join(base_dir, "Texture", "ToadFace", f"{kind}_{int(idx)}.png")
        tex = None
        # Primary: load straight from disk via Panda3D PNMImage (bypasses Ursina asset_folder quirks)
        try:
            from panda3d.core import PNMImage, Texture, Filename
            pnm = PNMImage()
            if pnm.read(Filename.fromOsSpecific(abs_path)):
                tex = Texture(f"toad_{kind}_{int(idx)}")
                tex.load(pnm)
        except Exception:
            tex = None
        # Fallback: builtins.loader.loadTexture
        if tex is None:
            try:
                from panda3d.core import Filename
                import builtins
                if hasattr(builtins, "loader") and builtins.loader is not None:
                    tex = builtins.loader.loadTexture(Filename.fromOsSpecific(abs_path))
            except Exception:
                tex = None
        if tex is not None:
            # Match panda3d-gltf's sRGB color space so mouth/eye lighting matches the head 1:1
            try:
                from panda3d.core import Texture as _Tex
                fmt = tex.getFormat()
                if fmt in (_Tex.F_rgba, _Tex.F_rgba8):
                    tex.setFormat(_Tex.F_srgb_alpha)
                elif fmt in (_Tex.F_rgb, _Tex.F_rgb8):
                    tex.setFormat(_Tex.F_srgb)
            except Exception:
                pass
            try:
                from panda3d.core import SamplerState
                if kind == "mouth":
                    tex.setWrapU(SamplerState.WM_clamp)
                    tex.setWrapV(SamplerState.WM_clamp)
                else:
                    tex.setWrapU(SamplerState.WM_clamp)
                    tex.setWrapV(SamplerState.WM_clamp)
                tex.setMinfilter(SamplerState.FT_linear)
                tex.setMagfilter(SamplerState.FT_linear)
            except Exception:
                pass
            cache[key] = tex
        return tex

    def _apply_face_tex(self, geoms: list[tuple[Any, GeomNode, int, list[Any]]], kind: str, slot: int) -> None:
        tex = self._load_face_tex(kind, slot)
        if tex is None:
            return
        for np, gnode, gi, stages in geoms:
            # 1. Override at GeomNode state level (2-arg addOnStage; 3rd arg raises TypeError in Panda3D!)
            try:
                state = gnode.getGeomState(gi)
                ta = state.getAttrib(TextureAttrib.getClassType())
                if ta is None:
                    ta = TextureAttrib.make()
                new_ta = ta
                for st in stages:
                    new_ta = new_ta.addOnStage(st, tex)
                gnode.setGeomState(gi, state.addAttrib(new_ta, 100))
            except Exception:
                pass
            # 2. Also override at NodePath level when the GeomNode holds just this mesh
            try:
                if gnode.getNumGeoms() == 1:
                    for st in stages:
                        np.setTexture(st, tex, 100)
                    np.setTexture(tex, 100)
            except Exception:
                pass

    def _set_eye_raw(self, eye_idx: int) -> None:
        if eye_idx == self._rendered_eye or not self._eye_geoms:
            return
        self._rendered_eye = eye_idx
        self._apply_face_tex(self._eye_geoms, "eye", eye_idx)

    def _set_mouth_raw(self, mouth_idx: int) -> None:
        if mouth_idx == self._rendered_mouth or not self._mouth_geoms:
            return
        self._rendered_mouth = mouth_idx
        self._apply_face_tex(self._mouth_geoms, "mouth", mouth_idx)

    def set_expression(self, eye: int | None = None, mouth: int | None = None) -> None:
        if self._is_custom_char:
            if self._is_meh and mouth is not None:
                self.current_mouth = int(mouth)
                if self._meh_mouth_node is not None and not self._meh_mouth_node.isEmpty():
                    # MouthClosed morph target: 0.0 = open, 1.0 = closed
                    w = 0.0 if self.current_mouth == TOAD_MOUTH_OPEN else (0.25 if self.current_mouth == TOAD_MOUTH_SMILE else 0.85)
                    try:
                        self._meh_mouth_node.setPos(w, 0.0, 0.0)
                    except Exception:
                        pass
            return
        if eye is not None:
            self.current_eye = int(eye)
            if eye != TOAD_EYE_OPEN:
                self._blink_phase = 0
                self._set_eye_raw(self.current_eye)
            elif self._blink_phase == 0:
                self._set_eye_raw(TOAD_EYE_OPEN)
        if mouth is not None:
            self.current_mouth = int(mouth)
            self._set_mouth_raw(self.current_mouth)

    def update_blink(self, dt: float) -> None:
        """Natural periodic eye blinking when holding the neutral open-eye expression."""
        if not self._eye_geoms or self.current_eye != TOAD_EYE_OPEN:
            return
        self._blink_timer -= dt
        if self._blink_timer > 0.0:
            return
        if self._blink_phase == 0:
            self._blink_phase = 1
            self._blink_timer = 0.045
            self._set_eye_raw(TOAD_EYE_HALF_BLINK)
        elif self._blink_phase == 1:
            self._blink_phase = 2
            self._blink_timer = 0.09
            self._set_eye_raw(TOAD_EYE_CLOSED)
        elif self._blink_phase == 2:
            self._blink_phase = 3
            self._blink_timer = 0.045
            self._set_eye_raw(TOAD_EYE_HALF_BLINK)
        else:
            self._blink_phase = 0
            self._blink_timer = random.uniform(2.6, 5.2)
            self._set_eye_raw(TOAD_EYE_OPEN)

    def destroy(self) -> None:
        try:
            if self.actor is not None and hasattr(self.actor, "cleanup"):
                self.actor.cleanup()
        except Exception:
            pass
        try:
            from ursina import destroy
            destroy(self.root)
        except Exception:
            pass


SCENE_COLOR_GRADES: dict[str, tuple[float, float, float, float]] = {
    "sunny_day": (1.06, 1.02, 0.92, 1.0),
    "coast_sunset": (1.08, 0.78, 0.62, 1.0),
    "lava_fortress": (0.58, 0.36, 0.32, 1.0),
    "default": (1.0, 1.0, 1.0, 1.0),
}


def apply_scene_color_grade(
    entity: Entity | None,
    preset: str = "default",
    scale_override: tuple[float, float, float, float] | None = None,
) -> None:
    """Tint a GLB or mesh reliably via Panda3D setColorScale without touching its embedded textures."""
    if entity is None:
        return
    rgba = scale_override if scale_override is not None else SCENE_COLOR_GRADES.get((preset or "default").lower(), (1.0, 1.0, 1.0, 1.0))
    try:
        entity.setColorScale(rgba[0], rgba[1], rgba[2], rgba[3])
    except Exception:
        pass


def create_blob_shadow(
    position: tuple[float, float, float] = (0.0, 0.0, 0.0),
    scale: float = 0.85,
    parent: Entity | None = None,
    alpha: float = 0.72,
) -> Entity:
    """Create a soft radial grounded contact shadow decal (works reliably on every GPU/GLB)."""
    from ursina.shaders import unlit_shader
    from data.assets import TEX_BLOB_SHADOW
    sh = Entity(
        parent=parent,
        model="quad",
        texture=TEX_BLOB_SHADOW,
        position=position,
        rotation_x=90,
        scale=(scale, scale, 1.0),
        double_sided=True,
        shader=unlit_shader,
        color=color.rgba(0.0, 0.0, 0.0, alpha),
    )
    try:
        sh.setTransparency(True)
        sh.setDepthWrite(False)
        from lighting import exclude_from_shadows
        exclude_from_shadows(sh)
    except Exception:
        pass
    return sh


def apply_reflective_material(
    entity: Entity,
    shininess: float = 72.0,
    spec: tuple[float, float, float] = (1.0, 0.96, 0.85),
    emit: tuple[float, float, float] | None = None,
) -> None:
    """Safe no-op kept for backwards compatibility; avoids overriding GLB textures with a black default Material."""
    try:
        entity.clearMaterial()
    except Exception:
        pass


def setup_scene_lighting(preset: str = "default") -> list[Any]:
    """Apply deterministic per-scene directional sunlight + real-time shadows via lighting.py."""
    from lighting import apply_scene_lighting
    return apply_scene_lighting(preset, shadows=True)

def enable_model_uv_scroll(entity: Entity, texture_path: str | None = None, tex_scale: tuple[float, float] = (1.0, 1.0)) -> None:
    """Apply an unlit shader and repeating texture so UV scrolling renders brightly and smoothly."""
    try:
        from panda3d.core import SamplerState
        from ursina.shaders import unlit_shader
        entity.shader = unlit_shader
        try:
            from lighting import exclude_from_shadows
            exclude_from_shadows(entity)
        except Exception:
            pass
        if texture_path:
            entity.texture = texture_path
        entity.texture_scale = tex_scale
        entity.color = color.white
        for tex in entity.findAllTextures():
            try:
                tex.setWrapU(SamplerState.WM_repeat)
                tex.setWrapV(SamplerState.WM_repeat)
            except Exception:
                pass
    except Exception:
        pass


def scroll_model_uv(entity: Entity, u_offset: float, v_offset: float) -> None:
    """Scroll UV offset across all TextureStages on GLTF/Panda3D child nodes reliably."""
    applied = False
    try:
        stages = list(entity.findAllTextureStages())
    except Exception:
        stages = []
    if stages:
        for st in stages:
            try:
                entity.setTexOffset(st, u_offset, v_offset)
                applied = True
            except Exception:
                pass
    try:
        entity.setTexOffset(TextureStage.getDefault(), u_offset, v_offset)
        applied = True
    except Exception:
        pass
    if not applied:
        try:
            entity.texture_offset = (u_offset, v_offset)
        except Exception:
            pass

TOAD_FACE_YAW_OFFSET = 180.0

def aim_camera_level(pos, target) -> None:
    """Position camera at ``pos`` looking level at ``target``."""
    from ursina import camera
    camera.position = pos
    camera.look_at(target)
    camera.rotation_z = 0



def separate_circle_actors(
    actors: list[Any],
    min_dist: float = 0.90,
    get_pos=None,
    set_pos=None,
    clamp_fn=None,
    iterations: int = 2,
) -> None:
    """Resolve pairwise XZ overlap so player characters never clip inside each other."""
    n = len(actors)
    if n < 2 or min_dist <= 0.0:
        return
    import math as _math
    _get = get_pos or (lambda a: (float(a.x), float(a.z)))
    _set = set_pos or (lambda a, x, z: (setattr(a, "x", x), setattr(a, "z", z)))
    for _ in range(max(1, iterations)):
        for i in range(n):
            ax, az = _get(actors[i])
            for j in range(i + 1, n):
                bx, bz = _get(actors[j])
                dx = bx - ax
                dz = bz - az
                dist = _math.hypot(dx, dz)
                if dist >= min_dist:
                    continue
                if dist < 1e-4:
                    ang = i * 2.1 + j * 1.3
                    nx, nz = _math.cos(ang), _math.sin(ang)
                    overlap = min_dist
                else:
                    nx, nz = dx / dist, dz / dist
                    overlap = min_dist - dist
                push = overlap * 0.5
                ax_n, az_n = ax - nx * push, az - nz * push
                bx_n, bz_n = bx + nx * push, bz + nz * push
                if clamp_fn is not None:
                    ax_n, az_n = clamp_fn(ax_n, az_n)
                    bx_n, bz_n = clamp_fn(bx_n, bz_n)
                _set(actors[i], ax_n, az_n)
                _set(actors[j], bx_n, bz_n)
                ax, az = ax_n, az_n


def lerp_angle(a: float, b: float, t: float) -> float:
    diff = (b - a + 180.0) % 360.0 - 180.0
    return a + diff * t


from coords import color_rgb  # noqa: E402,F401


class LeaderCrownTracker:
    """Renders a bobbing billboard crown icon above every player tied for 1st place."""

    def __init__(self, scale: float = 0.13, y_offset: float = 1.22) -> None:
        self.scale = float(scale)
        self.y_offset = float(y_offset)
        self._crowns: dict[int, Entity] = {}
        self._t = 0.0
        try:
            from settings import settings as _settings
            self._settings = _settings
        except Exception:
            self._settings = None

    def _get_or_create(self, slot: int) -> Entity:
        ent = self._crowns.get(slot)
        if ent is not None:
            return ent
        from ursina.shaders import unlit_shader
        from data.assets import TEX_LEADER_CROWN
        ent = Entity(
            parent=scene,
            model="quad",
            texture=TEX_LEADER_CROWN,
            scale=(self.scale, self.scale),
            double_sided=True,
            billboard=True,
            shader=unlit_shader,
            enabled=False,
        )
        try:
            ent.setTransparency(TransparencyAttrib.MAlpha)
            ent.setDepthWrite(False)
            ent.setBin("fixed", 42)
        except Exception:
            pass
        self._crowns[slot] = ent
        return ent

    def update(self, entries: list[tuple[int, Any, float | None, Any]], dt: float = 0.016) -> None:
        """entries: list of (slot, target_root_or_entity, y_offset_override_or_None, rank_key)."""
        self._t += float(dt)
        show = bool(getattr(self._settings, "show_leader_crown", True)) if self._settings is not None else True

        if not show or not entries:
            for ent in self._crowns.values():
                ent.enabled = False
            return

        # Only show crowns once someone has a positive/non-zero lead
        def _is_zero_key(k: Any) -> bool:
            if isinstance(k, (tuple, list)):
                return all((v == 0 or v == 0.0 or v is False) for v in k)
            return k == 0 or k == 0.0 or k is False or k is None

        max_key = max(e[3] for e in entries)
        show_any = not _is_zero_key(max_key)
        bob = math.sin(self._t * 4.5) * 0.03
        active_slots: set[int] = set()

        for slot, target, y_off, rank_key in entries:
            ent = self._get_or_create(int(slot))
            active_slots.add(int(slot))
            if not show_any or rank_key != max_key or target is None:
                ent.enabled = False
                continue
            try:
                vis = bool(getattr(target, "visible", True)) and bool(getattr(target, "enabled", True))
            except Exception:
                vis = True
            if not vis:
                ent.enabled = False
                continue
            try:
                px = float(target.x)
                py = float(target.y)
                pz = float(target.z)
            except Exception:
                ent.enabled = False
                continue
            yo = self.y_offset if y_off is None else float(y_off)
            ent.position = (px, py + yo + bob, pz)
            ent.enabled = True

        for slot, ent in list(self._crowns.items()):
            if slot not in active_slots:
                ent.enabled = False

    def hide_all(self) -> None:
        for ent in self._crowns.values():
            ent.enabled = False

    def clear(self) -> None:
        from ursina import destroy
        for ent in self._crowns.values():
            try:
                destroy(ent)
            except Exception:
                pass
        self._crowns.clear()

