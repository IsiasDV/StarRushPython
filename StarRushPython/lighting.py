"""Unified directional sunlight + real-time PCF shadow engine for Project Cubed Party.

Uses an explicit Panda3D GLSL 130 shader so directional sunlight and cast shadows work
reliably on every GLB model regardless of Ursina's Entity.default_shader or glTF PBR
material attributes. Fixed-angle presets are deterministic and JSON-serializable for
effortless host/client multiplayer sync.
"""

from __future__ import annotations

from typing import Any

from panda3d.core import (
    AmbientLight as P3DAmbientLight,
    BitMask32,
    DirectionalLight as P3DDirectionalLight,
    Shader as P3DShader,
)
from ursina import Vec3, destroy, scene

# Dedicated bitmask so transparent overlays (water, fog, sky, blob shadows) never cast shadows
SHADOW_CASTER_MASK = BitMask32.bit(3)

_VERT_GLSL = """#version 130
in vec4 p3d_Vertex;
in vec3 p3d_Normal;
in vec2 p3d_MultiTexCoord0;

uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelViewMatrix;
uniform mat4 p3d_ModelMatrix;
uniform mat4 p3d_TextureMatrix;

uniform struct p3d_LightSourceParameters {
    vec4 color;
    vec4 position;
    vec4 spotDirection;
    float spotExponent;
    float spotCutoff;
    float spotCosCutoff;
    sampler2DShadow shadowMap;
    mat4 shadowViewMatrix;
} p3d_LightSource[1];

out vec2 v_uv;
out vec3 v_world_normal;
out vec4 v_shadow_coord;

void main() {
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
    v_uv = (p3d_TextureMatrix * vec4(p3d_MultiTexCoord0, 0.0, 1.0)).xy;
    v_world_normal = normalize(mat3(p3d_ModelMatrix) * p3d_Normal);
    vec4 view_pos = p3d_ModelViewMatrix * p3d_Vertex;
    v_shadow_coord = p3d_LightSource[0].shadowViewMatrix * view_pos;
}
"""

_FRAG_GLSL = """#version 130
uniform sampler2D p3d_Texture0;
uniform vec4 p3d_ColorScale;

uniform struct p3d_LightSourceParameters {
    vec4 color;
    vec4 position;
    vec4 spotDirection;
    float spotExponent;
    float spotCutoff;
    float spotCosCutoff;
    sampler2DShadow shadowMap;
    mat4 shadowViewMatrix;
} p3d_LightSource[1];

uniform vec3 u_sun_dir;
uniform vec3 u_sun_color;
uniform vec3 u_fill_dir;
uniform vec3 u_fill_color;
uniform vec3 u_ambient_color;
uniform int u_use_shadow;
uniform float u_shadow_texel;

in vec2 v_uv;
in vec3 v_world_normal;
in vec4 v_shadow_coord;

out vec4 fragColor;

float compute_shadow(vec4 sc, float ndotl) {
    if (u_use_shadow == 0) {
        return 1.0;
    }
    vec3 proj = sc.xyz / max(sc.w, 0.0001);
    if (proj.x < 0.0 || proj.x > 1.0 || proj.y < 0.0 || proj.y > 1.0 || proj.z < 0.0 || proj.z > 1.0) {
        return 1.0;
    }
    float bias = max(0.0045 * (1.0 - ndotl), 0.0018);
    float z = proj.z - bias;
    float o = u_shadow_texel * 0.75;
    float sum = texture(p3d_LightSource[0].shadowMap, vec3(proj.xy + vec2(-o, -o), z))
              + texture(p3d_LightSource[0].shadowMap, vec3(proj.xy + vec2( o, -o), z))
              + texture(p3d_LightSource[0].shadowMap, vec3(proj.xy + vec2(-o,  o), z))
              + texture(p3d_LightSource[0].shadowMap, vec3(proj.xy + vec2( o,  o), z));
    return sum * 0.25;
}

void main() {
    vec4 tex = texture(p3d_Texture0, v_uv);
    vec4 base = tex * p3d_ColorScale;
    if (base.a < 0.02) {
        discard;
    }
    vec3 n = normalize(v_world_normal);
    float sun_ndotl = max(dot(n, normalize(u_sun_dir)), 0.0);
    float fill_ndotl = max(dot(n, normalize(u_fill_dir)), 0.0);
    float shadow = compute_shadow(v_shadow_coord, sun_ndotl);
    // Gentle wrap on sunlit diffuse so curved surfaces (Toad caps, walls) read smoothly
    float sun_term = (sun_ndotl * 0.85 + 0.15 * max(dot(n, normalize(u_sun_dir)) * 0.5 + 0.5, 0.0)) * shadow;
    vec3 light_accum = u_ambient_color + u_fill_color * fill_ndotl + u_sun_color * sun_term;
    fragColor = vec4(base.rgb * light_accum, base.a);
}
"""

_UNLIT_VERT_GLSL = """#version 130
in vec4 p3d_Vertex;
in vec2 p3d_MultiTexCoord0;
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_TextureMatrix;
out vec2 v_uv;
void main() {
    gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex;
    v_uv = (p3d_TextureMatrix * vec4(p3d_MultiTexCoord0, 0.0, 1.0)).xy;
}
"""

_UNLIT_FRAG_GLSL = """#version 130
uniform sampler2D p3d_Texture0;
uniform vec4 p3d_ColorScale;
in vec2 v_uv;
out vec4 fragColor;
void main() {
    vec4 tex = texture(p3d_Texture0, v_uv);
    vec4 base = tex * p3d_ColorScale;
    if (base.a < 0.01) {
        discard;
    }
    fragColor = base;
}
"""

_CACHED_SHADER: P3DShader | None = None
_CACHED_UNLIT_SHADER: P3DShader | None = None
_ACTIVE_STATE: dict[str, Any] | None = None
_ACTIVE_SHADOWS: bool = True

# Balanced energy budget:
#   - shadow side (ambient + fill) sits around ~0.32-0.46 so cast shadows are unmistakable
#   - lit side (ambient + fill + sun) reaches ~1.05-1.25 for crisp warm sunlight contrast
LIGHTING_PRESETS: dict[str, dict[str, Any]] = {
    "sunny_day": {
        "preset": "sunny_day",
        "sun_dir": (0.85, -1.15, -0.55),
        "sun_color": (1.05, 0.98, 0.84, 1.0),
        "fill_dir": (-0.65, -0.45, 0.80),
        "fill_color": (0.14, 0.18, 0.28, 1.0),
        "ambient_color": (0.30, 0.34, 0.44, 1.0),
        "shadow_res": (1024, 1024),
        "shadow_center": (0.0, 0.5, 0.0),
        "shadow_size": 18.0,
        "shadow_dist": 34.0,
        "shadow_near": 4.0,
        "shadow_far": 85.0,
    },
    "coast_sunset": {
        "preset": "coast_sunset",
        "sun_dir": (1.35, -0.90, 0.65),
        "sun_color": (1.15, 0.72, 0.42, 1.0),
        "fill_dir": (-1.20, -0.55, -0.90),
        "fill_color": (0.14, 0.18, 0.32, 1.0),
        "ambient_color": (0.30, 0.22, 0.24, 1.0),
        "shadow_res": (1024, 1024),
        "shadow_center": (0.0, 0.8, 0.0),
        "shadow_size": 22.0,
        "shadow_dist": 40.0,
        "shadow_near": 4.0,
        "shadow_far": 100.0,
    },
    "lava_fortress": {
        "preset": "lava_fortress",
        "sun_dir": (0.80, -1.15, -0.65),
        "sun_color": (1.15, 0.58, 0.30, 1.0),
        "fill_dir": (-0.85, -0.70, 0.95),
        "fill_color": (0.14, 0.12, 0.26, 1.0),
        "ambient_color": (0.26, 0.18, 0.20, 1.0),
        "shadow_res": (1024, 1024),
        "shadow_center": (0.0, 1.0, 0.0),
        "shadow_size": 16.0,
        "shadow_dist": 32.0,
        "shadow_near": 4.0,
        "shadow_far": 80.0,
    },
    "swift_ascend": {
        "preset": "swift_ascend",
        "sun_dir": (0.85, -1.35, -0.55),
        "sun_color": (1.05, 0.98, 0.88, 1.0),
        "fill_dir": (-0.70, -0.45, 0.75),
        "fill_color": (0.12, 0.16, 0.26, 1.0),
        "ambient_color": (0.30, 0.34, 0.44, 1.0),
        "shadow_res": (1024, 1024),
        "shadow_center": (0.0, 4.0, 6.0),
        "shadow_size": 20.0,
        "shadow_dist": 38.0,
        "shadow_near": 4.0,
        "shadow_far": 95.0,
    },
    "boss_arena": {
        "preset": "boss_arena",
        "sun_dir": (0.65, -1.25, 0.70),
        "sun_color": (1.05, 0.94, 0.78, 1.0),
        "fill_dir": (-0.80, -0.50, -0.70),
        "fill_color": (0.14, 0.16, 0.26, 1.0),
        "ambient_color": (0.28, 0.30, 0.38, 1.0),
        "shadow_res": (1024, 1024),
        "shadow_center": (0.0, 1.0, 0.0),
        "shadow_size": 12.0,
        "shadow_dist": 26.0,
        "shadow_near": 2.0,
        "shadow_far": 65.0,
    },
    "default": {
        "preset": "default",
        "sun_dir": (0.85, -1.30, -0.65),
        "sun_color": (1.05, 0.98, 0.88, 1.0),
        "fill_dir": None,
        "fill_color": None,
        "ambient_color": (0.30, 0.32, 0.42, 1.0),
        "shadow_res": (1024, 1024),
        "shadow_center": (0.0, 0.5, 0.0),
        "shadow_size": 20.0,
        "shadow_dist": 34.0,
        "shadow_near": 4.0,
        "shadow_far": 85.0,
    },
}


def _get_shadow_shader() -> P3DShader | None:
    global _CACHED_SHADER
    if _CACHED_SHADER is not None:
        return _CACHED_SHADER
    try:
        _CACHED_SHADER = P3DShader.make(P3DShader.SL_GLSL, _VERT_GLSL, _FRAG_GLSL)
    except Exception as exc:
        print(f"[LIGHTING] Failed to compile shadow shader: {exc}")
        _CACHED_SHADER = None
    return _CACHED_SHADER


def _get_unlit_uv_shader() -> P3DShader | None:
    global _CACHED_UNLIT_SHADER
    if _CACHED_UNLIT_SHADER is not None:
        return _CACHED_UNLIT_SHADER
    try:
        _CACHED_UNLIT_SHADER = P3DShader.make(P3DShader.SL_GLSL, _UNLIT_VERT_GLSL, _UNLIT_FRAG_GLSL)
    except Exception as exc:
        print(f"[LIGHTING] Failed to compile unlit UV shader: {exc}")
        _CACHED_UNLIT_SHADER = None
    return _CACHED_UNLIT_SHADER


def get_lighting_state(preset: str = "default") -> dict[str, Any]:
    """Return a JSON-serializable snapshot of a lighting preset for multiplayer sync."""
    key = (preset or "default").lower()
    cfg = LIGHTING_PRESETS.get(key, LIGHTING_PRESETS["default"])
    return {
        "preset": cfg["preset"],
        "sun_dir": list(cfg["sun_dir"]),
        "sun_color": list(cfg["sun_color"]),
        "fill_dir": list(cfg["fill_dir"]) if cfg.get("fill_dir") is not None else None,
        "fill_color": list(cfg["fill_color"]) if cfg.get("fill_color") is not None else None,
        "ambient_color": list(cfg["ambient_color"]),
        "shadow_res": list(cfg["shadow_res"]),
        "shadow_center": list(cfg["shadow_center"]),
        "shadow_size": float(cfg["shadow_size"]),
        "shadow_dist": float(cfg.get("shadow_dist", 34.0)),
        "shadow_near": float(cfg.get("shadow_near", 4.0)),
        "shadow_far": float(cfg.get("shadow_far", 90.0)),
    }


def exclude_from_shadows(entity: Any) -> None:
    """Prevent non-solid overlay entities (water, fog, sky, lava, blob shadows) from casting or receiving lit shadows."""
    if entity is None:
        return
    try:
        entity._skip_lit_shader = True
    except Exception:
        pass
    try:
        entity.hide(SHADOW_CASTER_MASK)
    except Exception:
        pass
    try:
        unlit_sh = _get_unlit_uv_shader()
        if unlit_sh is not None:
            entity.setShader(unlit_sh, 20)
    except Exception:
        pass


def _apply_shader_uniforms(node: Any, cfg: dict[str, Any], shadows: bool) -> None:
    shader = _get_shadow_shader()
    if shader is None or node is None:
        return
    # sun_dir in config points FROM sun TO world; shader wants direction TOWARD sun
    sd = Vec3(*cfg.get("sun_dir", (0.85, -1.30, -0.65)))
    if sd.length() < 1e-4:
        sd = Vec3(0.85, -1.30, -0.65)
    to_sun = (-sd).normalized()
    sc = cfg.get("sun_color", (1.05, 0.98, 0.88, 1.0))

    fd_raw = cfg.get("fill_dir")
    fc_raw = cfg.get("fill_color")
    if fd_raw is not None and fc_raw is not None:
        to_fill = (-Vec3(*fd_raw)).normalized()
        fc = (float(fc_raw[0]), float(fc_raw[1]), float(fc_raw[2]))
    else:
        to_fill = Vec3(0.0, 1.0, 0.0)
        fc = (0.0, 0.0, 0.0)

    ac = cfg.get("ambient_color", (0.30, 0.32, 0.42, 1.0))
    res_w = int(cfg.get("shadow_res", (1024, 1024))[0])
    texel = 1.0 / max(256.0, float(res_w))

    # Higher priority (10) guarantees this overrides any Ursina Entity.default_shader / glTF shader
    node.setShader(shader, 10)
    node.setShaderInput("u_sun_dir", (float(to_sun.x), float(to_sun.y), float(to_sun.z)))
    node.setShaderInput("u_sun_color", (float(sc[0]), float(sc[1]), float(sc[2])))
    node.setShaderInput("u_fill_dir", (float(to_fill.x), float(to_fill.y), float(to_fill.z)))
    node.setShaderInput("u_fill_color", fc)
    node.setShaderInput("u_ambient_color", (float(ac[0]), float(ac[1]), float(ac[2])))
    node.setShaderInput("u_use_shadow", 1 if shadows else 0)
    node.setShaderInput("u_shadow_texel", texel)


def apply_lit_shader(entity: Any) -> bool:
    """Apply the active scene's directional sunlight + shadow shader to a 3D entity."""
    if entity is None or _ACTIVE_STATE is None:
        return False
    if getattr(entity, "_skip_lit_shader", False):
        return False
    try:
        _apply_shader_uniforms(entity, _ACTIVE_STATE, _ACTIVE_SHADOWS)
        return True
    except Exception:
        return False


def clear_scene_lighting(lights: list[Any] | None = None) -> None:
    """Remove scene lights and detach shaders safely on scene exit."""
    global _ACTIVE_STATE
    _ACTIVE_STATE = None
    try:
        scene.clearLight()
    except Exception:
        pass
    try:
        scene.clearShader()
    except Exception:
        pass
    if lights:
        for lt in lights:
            try:
                if hasattr(lt, "removeNode"):
                    lt.removeNode()
                else:
                    destroy(lt)
            except Exception:
                pass
        lights.clear()


def apply_scene_lighting(
    preset_or_state: str | dict[str, Any] = "default",
    *,
    shadows: bool = True,
) -> list[Any]:
    """Apply directional sunlight + real-time PCF shadows + balanced ambient fill.

    Installs a Panda3D DirectionalLight shadow caster for the shadow map and stores the
    active preset so apply_lit_shader(entity) and apply_lighting_to_scene() can override
    Ursina's Entity.default_shader (e.g. unlit_shader) on every 3D mesh in the scene.
    """
    global _ACTIVE_STATE, _ACTIVE_SHADOWS
    if isinstance(preset_or_state, dict):
        cfg = dict(preset_or_state)
    else:
        key = (preset_or_state or "default").lower()
        cfg = dict(LIGHTING_PRESETS.get(key, LIGHTING_PRESETS["default"]))

    _ACTIVE_STATE = cfg
    _ACTIVE_SHADOWS = bool(shadows)

    try:
        scene.clearLight()
    except Exception:
        pass
    try:
        scene.clearShader()
    except Exception:
        pass

    created: list[Any] = []

    sun_dir_raw = Vec3(*cfg.get("sun_dir", (0.85, -1.30, -0.65)))
    if sun_dir_raw.length() < 1e-4:
        sun_dir_raw = Vec3(0.85, -1.30, -0.65)
    sun_dir = sun_dir_raw.normalized()
    center = Vec3(*cfg.get("shadow_center", (0.0, 0.5, 0.0)))
    dist = float(cfg.get("shadow_dist", 34.0))
    film_half = float(cfg.get("shadow_size", 20.0))
    near = float(cfg.get("shadow_near", 4.0))
    far = float(cfg.get("shadow_far", 90.0))
    res_w, res_h = cfg.get("shadow_res", (1024, 1024))
    sc = cfg.get("sun_color", (1.05, 0.98, 0.88, 1.0))

    # Primary shadow-casting directional sun.
    # It is intentionally the ONLY Panda3D light attached to `scene` (at priority 100)
    # so it is 100% guaranteed to bind to p3d_LightSource[0] on every window (host & client).
    # Fill & ambient lighting are passed directly as GLSL uniforms (u_fill_*, u_ambient_color).
    sun = P3DDirectionalLight("SceneSun")
    sun.setColor((float(sc[0]), float(sc[1]), float(sc[2]), float(sc[3])))
    caster_ok = False
    if shadows:
        try:
            sun.setShadowCaster(True, int(res_w), int(res_h), -10)
            sun.setCameraMask(SHADOW_CASTER_MASK)
            lens = sun.getLens()
            lens.setFilmSize(film_half * 2.0, film_half * 2.0)
            lens.setNearFar(near, far)
            caster_ok = bool(sun.isShadowCaster())
        except Exception as exc:
            print(f"[LIGHTING] setShadowCaster({res_w}x{res_h}) failed: {exc}; retrying 1024x1024")
            try:
                sun.setShadowCaster(True, 1024, 1024, -10)
                sun.setCameraMask(SHADOW_CASTER_MASK)
                lens = sun.getLens()
                lens.setFilmSize(film_half * 2.0, film_half * 2.0)
                lens.setNearFar(near, far)
                caster_ok = bool(sun.isShadowCaster())
            except Exception as exc2:
                print(f"[LIGHTING] shadow fallback failed: {exc2}")
    sun_np = scene.attachNewNode(sun)
    sun_np.setPos(center - sun_dir * dist)
    sun_np.lookAt(center)
    scene.setLight(sun_np, 100)
    created.append(sun_np)

    # Apply shader at scene level (priority 10 overrides Entity.default_shader on 3D children).
    # Entities marked with exclude_from_shadows() (water, fog, lava, sky, blob shadows)
    # keep _UNLIT_UV_SHADER at priority 20.
    try:
        _apply_shader_uniforms(scene, cfg, bool(shadows and caster_ok))
    except Exception as exc:
        print(f"[LIGHTING] apply_scene_lighting shader error: {exc}")

    print(
        f"[LIGHTING] Applied preset='{cfg.get('preset')}' shadows={shadows} caster={caster_ok} "
        f"res={res_w}x{res_h} sun_dir={tuple(round(x, 2) for x in sun_dir)}"
    )
    return created
