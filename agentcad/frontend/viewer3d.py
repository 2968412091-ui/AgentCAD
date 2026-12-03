"""Zero-CDN, 100% offline WebGL binary/ASCII STL 3D engineering viewport for Streamlit."""

from __future__ import annotations

import base64
from pathlib import Path


def build_webgl_stl_viewer_html(
    stl_path: Path | str,
    *,
    title: str = "AgentCAD 3D B-Rep Mesh Viewport",
    height_px: int = 470,
) -> str:
    """Return a self-contained HTML+WebGL viewer rendering the real STL file with zero CDN calls."""
    p = Path(stl_path)
    raw_bytes = p.read_bytes() if p.exists() else b""
    b64_stl = base64.b64encode(raw_bytes).decode("ascii")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    background: #0f172a;
    color: #e2e8f0;
    font-family: "Segoe UI", "Microsoft YaHei", sans-serif;
    overflow: hidden;
  }}
  .viewport-wrap {{
    position: relative;
    width: 100%;
    height: {height_px}px;
    border: 1px solid #334155;
    border-radius: 6px;
    overflow: hidden;
    background: radial-gradient(circle at 50% 35%, #1e293b 0%, #0b1120 100%);
  }}
  canvas {{
    width: 100%;
    height: 100%;
    display: block;
    cursor: grab;
  }}
  canvas:active {{ cursor: grabbing; }}
  .hud-top {{
    position: absolute;
    top: 10px;
    left: 12px;
    right: 12px;
    display: flex;
    justify-content: space-between;
    align-items: center;
    pointer-events: none;
  }}
  .hud-badge {{
    background: rgba(15, 23, 42, 0.82);
    border: 1px solid #475569;
    padding: 4px 10px;
    border-radius: 4px;
    font-size: 12px;
    color: #cbd5e1;
  }}
  .toolbar {{
    display: flex;
    gap: 6px;
    pointer-events: auto;
  }}
  .toolbar button {{
    background: rgba(30, 41, 59, 0.9);
    color: #f8fafc;
    border: 1px solid #475569;
    border-radius: 4px;
    padding: 4px 9px;
    font-size: 11px;
    cursor: pointer;
  }}
  .toolbar button:hover {{
    background: #2563eb;
    border-color: #3b82f6;
  }}
  .hud-bottom {{
    position: absolute;
    bottom: 8px;
    left: 12px;
    right: 12px;
    display: flex;
    justify-content: space-between;
    font-size: 11px;
    color: #94a3b8;
    pointer-events: none;
  }}
</style>
</head>
<body>
<div class="viewport-wrap">
  <canvas id="cadCanvas"></canvas>
  <div class="hud-top">
    <div class="hud-badge" id="meshInfo">{title}</div>
    <div class="toolbar">
      <button onclick="setPreset('iso')">等轴测 (ISO)</button>
      <button onclick="setPreset('top')">俯视 (XY)</button>
      <button onclick="setPreset('front')">正视 (XZ)</button>
      <button onclick="toggleWire()">网格边线</button>
    </div>
  </div>
  <div class="hud-bottom">
    <span id="bboxInfo">正在解析 OpenCASCADE STL 网格...</span>
    <span>左键旋转 | 滚轮缩放 | 右键平移 (真实 B-Rep 导出网格)</span>
  </div>
</div>

<script>
(function() {{
  const b64Data = "{b64_stl}";
  const canvas = document.getElementById("cadCanvas");
  const gl = canvas.getContext("webgl", {{ antialias: true, preserveDrawingBuffer: true }});
  const infoEl = document.getElementById("meshInfo");
  const bboxEl = document.getElementById("bboxInfo");

  if (!gl || !b64Data) {{
    bboxEl.textContent = "未加载 STL 数据或浏览器不支持 WebGL";
    return;
  }}

  function decodeBase64ToArrayBuffer(b64) {{
    const bin = atob(b64);
    const len = bin.length;
    const bytes = new Uint8Array(len);
    for (let i = 0; i < len; i++) bytes[i] = bin.charCodeAt(i);
    return bytes.buffer;
  }}

  function parseSTL(buffer) {{
    const dv = new DataView(buffer);
    if (buffer.byteLength < 84) return null;
    const triCount = dv.getUint32(80, true);
    const expectedLen = 84 + triCount * 50;
    let positions, normals;

    if (expectedLen === buffer.byteLength) {{
      positions = new Float32Array(triCount * 9);
      normals = new Float32Array(triCount * 9);
      let offset = 84;
      for (let i = 0; i < triCount; i++) {{
        let nx = dv.getFloat32(offset, true);
        let ny = dv.getFloat32(offset + 4, true);
        let nz = dv.getFloat32(offset + 8, true);
        const v0x = dv.getFloat32(offset + 12, true), v0y = dv.getFloat32(offset + 16, true), v0z = dv.getFloat32(offset + 20, true);
        const v1x = dv.getFloat32(offset + 24, true), v1y = dv.getFloat32(offset + 28, true), v1z = dv.getFloat32(offset + 32, true);
        const v2x = dv.getFloat32(offset + 36, true), v2y = dv.getFloat32(offset + 40, true), v2z = dv.getFloat32(offset + 44, true);
        if (Math.hypot(nx, ny, nz) < 1e-5) {{
          const ux = v1x - v0x, uy = v1y - v0y, uz = v1z - v0z;
          const vx = v2x - v0x, vy = v2y - v0y, vz = v2z - v0z;
          nx = uy * vz - uz * vy;
          ny = uz * vx - ux * vz;
          nz = ux * vy - uy * vx;
          const nl = Math.hypot(nx, ny, nz) || 1.0;
          nx /= nl; ny /= nl; nz /= nl;
        }}
        const base = i * 9;
        positions[base] = v0x; positions[base+1] = v0y; positions[base+2] = v0z;
        positions[base+3] = v1x; positions[base+4] = v1y; positions[base+5] = v1z;
        positions[base+6] = v2x; positions[base+7] = v2y; positions[base+8] = v2z;
        for (let k = 0; k < 9; k += 3) {{
          normals[base+k] = nx; normals[base+k+1] = ny; normals[base+k+2] = nz;
        }}
        offset += 50;
      }}
    }} else {{
      const text = new TextDecoder("utf-8").decode(buffer);
      const verts = [];
      const norms = [];
      const reVert = /vertex\\s+([+-]?\\d*\\.?\\d+(?:[eE][+-]?\\d+)?)\\s+([+-]?\\d*\\.?\\d+(?:[eE][+-]?\\d+)?)\\s+([+-]?\\d*\\.?\\d+(?:[eE][+-]?\\d+)?)/g;
      let m;
      while ((m = reVert.exec(text)) !== null) {{
        verts.push(parseFloat(m[1]), parseFloat(m[2]), parseFloat(m[3]));
      }}
      for (let i = 0; i < verts.length; i += 9) {{
        const ux = verts[i+3]-verts[i], uy = verts[i+4]-verts[i+1], uz = verts[i+5]-verts[i+2];
        const vx = verts[i+6]-verts[i], vy = verts[i+7]-verts[i+1], vz = verts[i+8]-verts[i+2];
        let nx = uy*vz - uz*vy, ny = uz*vx - ux*vz, nz = ux*vy - uy*vx;
        const nl = Math.hypot(nx, ny, nz) || 1.0;
        nx /= nl; ny /= nl; nz /= nl;
        for (let k = 0; k < 3; k++) norms.push(nx, ny, nz);
      }}
      positions = new Float32Array(verts);
      normals = new Float32Array(norms);
    }}

    let minX=Infinity, minY=Infinity, minZ=Infinity, maxX=-Infinity, maxY=-Infinity, maxZ=-Infinity;
    for (let i = 0; i < positions.length; i += 3) {{
      const x = positions[i], y = positions[i+1], z = positions[i+2];
      if (x < minX) minX = x; if (x > maxX) maxX = x;
      if (y < minY) minY = y; if (y > maxY) maxY = y;
      if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
    }}
    const cx = (minX + maxX) * 0.5, cy = (minY + maxY) * 0.5, cz = (minZ + maxZ) * 0.5;
    const dx = maxX - minX, dy = maxY - minY, dz = maxZ - minZ;
    const maxSpan = Math.max(dx, dy, dz, 1.0);
    for (let i = 0; i < positions.length; i += 3) {{
      positions[i] = (positions[i] - cx) / maxSpan;
      positions[i+1] = (positions[i+1] - cy) / maxSpan;
      positions[i+2] = (positions[i+2] - cz) / maxSpan;
    }}

    // Build edge line buffer for sharp feature creases / wireframe
    const edgeVerts = new Float32Array(positions.length * 2);
    let ew = 0;
    for (let i = 0; i < positions.length; i += 9) {{
      edgeVerts[ew++] = positions[i];   edgeVerts[ew++] = positions[i+1]; edgeVerts[ew++] = positions[i+2];
      edgeVerts[ew++] = positions[i+3]; edgeVerts[ew++] = positions[i+4]; edgeVerts[ew++] = positions[i+5];
      edgeVerts[ew++] = positions[i+3]; edgeVerts[ew++] = positions[i+4]; edgeVerts[ew++] = positions[i+5];
      edgeVerts[ew++] = positions[i+6]; edgeVerts[ew++] = positions[i+7]; edgeVerts[ew++] = positions[i+8];
      edgeVerts[ew++] = positions[i+6]; edgeVerts[ew++] = positions[i+7]; edgeVerts[ew++] = positions[i+8];
      edgeVerts[ew++] = positions[i];   edgeVerts[ew++] = positions[i+1]; edgeVerts[ew++] = positions[i+2];
    }}

    return {{ positions, normals, edgeVerts, vertexCount: positions.length / 3, dx, dy, dz }};
  }}

  const mesh = parseSTL(decodeBase64ToArrayBuffer(b64Data));
  if (!mesh) return;

  infoEl.textContent = "{title} | 三角面片: " + (mesh.vertexCount / 3);
  bboxEl.textContent = "实测外包络尺寸: " + mesh.dx.toFixed(2) + " x " + mesh.dy.toFixed(2) + " x " + mesh.dz.toFixed(2) + " mm";

  const vsSrc = `
    attribute vec3 aPos;
    attribute vec3 aNorm;
    uniform mat4 uMVP;
    uniform mat3 uNormalMat;
    varying vec3 vNorm;
    varying vec3 vPos;
    void main() {{
      vNorm = normalize(uNormalMat * aNorm);
      vPos = aPos;
      gl_Position = uMVP * vec4(aPos, 1.0);
    }}
  `;
  const fsSrc = `
    precision mediump float;
    varying vec3 vNorm;
    varying vec3 vPos;
    uniform int uIsWire;
    void main() {{
      if (uIsWire == 1) {{
        gl_FragColor = vec4(0.12, 0.22, 0.36, 0.55);
        return;
      }}
      vec3 n = normalize(vNorm);
      vec3 l1 = normalize(vec3(0.55, 0.65, 0.85));
      vec3 l2 = normalize(vec3(-0.6, -0.4, 0.35));
      float diff1 = max(dot(n, l1), 0.0);
      float diff2 = max(dot(n, l2), 0.0) * 0.38;
      vec3 halfVec = normalize(l1 + vec3(0.0, 0.0, 1.0));
      float spec = pow(max(dot(n, halfVec), 0.0), 36.0) * 0.42;
      vec3 baseSteel = vec3(0.56, 0.67, 0.80);
      vec3 col = baseSteel * (0.26 + 0.68 * diff1 + diff2) + vec3(spec);
      gl_FragColor = vec4(col, 1.0);
    }}
  `;

  function compileShader(type, src) {{
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    return s;
  }}
  const prog = gl.createProgram();
  gl.attachShader(prog, compileShader(gl.VERTEX_SHADER, vsSrc));
  gl.attachShader(prog, compileShader(gl.FRAGMENT_SHADER, fsSrc));
  gl.linkProgram(prog);
  gl.useProgram(prog);

  const posBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
  gl.bufferData(gl.ARRAY_BUFFER, mesh.positions, gl.STATIC_DRAW);

  const normBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, normBuf);
  gl.bufferData(gl.ARRAY_BUFFER, mesh.normals, gl.STATIC_DRAW);

  const edgeBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, edgeBuf);
  gl.bufferData(gl.ARRAY_BUFFER, mesh.edgeVerts, gl.STATIC_DRAW);

  // Reference XY floor grid
  const gridArr = [];
  for (let i = -5; i <= 5; i++) {{
    const g = i * 0.16;
    gridArr.push(g, -0.8, -0.52, g, 0.8, -0.52);
    gridArr.push(-0.8, g, -0.52, 0.8, g, -0.52);
  }}
  const gridVerts = new Float32Array(gridArr);
  const gridBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, gridBuf);
  gl.bufferData(gl.ARRAY_BUFFER, gridVerts, gl.STATIC_DRAW);

  const aPos = gl.getAttribLocation(prog, "aPos");
  const aNorm = gl.getAttribLocation(prog, "aNorm");
  const uMVP = gl.getUniformLocation(prog, "uMVP");
  const uNormalMat = gl.getUniformLocation(prog, "uNormalMat");
  const uIsWire = gl.getUniformLocation(prog, "uIsWire");

  let rotX = -1.02, rotZ = 0.68, dist = 1.95, panX = 0.0, panY = -0.02;
  let showWire = false;

  window.setPreset = function(mode) {{
    panX = 0.0; panY = 0.0; dist = 1.95;
    if (mode === "iso") {{ rotX = -1.02; rotZ = 0.68; }}
    else if (mode === "top") {{ rotX = 0.0; rotZ = 0.0; }}
    else if (mode === "front") {{ rotX = -Math.PI / 2; rotZ = 0.0; }}
    draw();
  }};
  window.toggleWire = function() {{
    showWire = !showWire;
    draw();
  }};

  function mat4Mul(a, b) {{
    const out = new Float32Array(16);
    for (let c = 0; c < 4; c++) {{
      for (let r = 0; r < 4; r++) {{
        out[c*4+r] = a[0*4+r]*b[c*4+0] + a[1*4+r]*b[c*4+1] + a[2*4+r]*b[c*4+2] + a[3*4+r]*b[c*4+3];
      }}
    }}
    return out;
  }}

  function perspective(fov, aspect, near, far) {{
    const f = 1.0 / Math.tan(fov / 2);
    const nf = 1 / (near - far);
    return new Float32Array([
      f / aspect, 0, 0, 0,
      0, f, 0, 0,
      0, 0, (far + near) * nf, -1,
      0, 0, (2 * far * near) * nf, 0
    ]);
  }}

  function rotXMat(rad) {{
    const c = Math.cos(rad), s = Math.sin(rad);
    return new Float32Array([1,0,0,0, 0,c,s,0, 0,-s,c,0, 0,0,0,1]);
  }}
  function rotZMat(rad) {{
    const c = Math.cos(rad), s = Math.sin(rad);
    return new Float32Array([c,s,0,0, -s,c,0,0, 0,0,1,0, 0,0,0,1]);
  }}
  function transMat(x, y, z) {{
    return new Float32Array([1,0,0,0, 0,1,0,0, 0,0,1,0, x,y,z,1]);
  }}

  function draw() {{
    const dpr = window.devicePixelRatio || 1;
    const w = Math.floor(canvas.clientWidth * dpr);
    const h = Math.floor(canvas.clientHeight * dpr);
    if (canvas.width !== w || canvas.height !== h) {{
      canvas.width = w; canvas.height = h;
    }}
    gl.viewport(0, 0, w, h);
    gl.enable(gl.DEPTH_TEST);
    gl.clearColor(0.06, 0.09, 0.16, 1.0);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);

    const proj = perspective(0.68, w / Math.max(h, 1), 0.1, 20.0);
    const modelRot = mat4Mul(rotXMat(rotX), rotZMat(rotZ));
    const view = mat4Mul(transMat(panX, panY, -dist), modelRot);
    const mvp = mat4Mul(proj, view);
    const nMat = new Float32Array([
      modelRot[0], modelRot[1], modelRot[2],
      modelRot[4], modelRot[5], modelRot[6],
      modelRot[8], modelRot[9], modelRot[10]
    ]);

    gl.uniformMatrix4fv(uMVP, false, mvp);
    gl.uniformMatrix3fv(uNormalMat, false, nMat);

    // Draw reference grid
    gl.uniform1i(uIsWire, 1);
    gl.disableVertexAttribArray(aNorm);
    gl.vertexAttrib3f(aNorm, 0, 0, 1);
    gl.bindBuffer(gl.ARRAY_BUFFER, gridBuf);
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);
    gl.drawArrays(gl.LINES, 0, gridVerts.length / 3);

    // Draw shaded solid
    gl.enable(gl.POLYGON_OFFSET_FILL);
    gl.polygonOffset(1.0, 1.0);
    gl.uniform1i(uIsWire, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.enableVertexAttribArray(aPos);
    gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, normBuf);
    gl.enableVertexAttribArray(aNorm);
    gl.vertexAttribPointer(aNorm, 3, gl.FLOAT, false, 0, 0);
    gl.drawArrays(gl.TRIANGLES, 0, mesh.vertexCount);
    gl.disable(gl.POLYGON_OFFSET_FILL);

    if (showWire) {{
      gl.uniform1i(uIsWire, 1);
      gl.disableVertexAttribArray(aNorm);
      gl.bindBuffer(gl.ARRAY_BUFFER, edgeBuf);
      gl.vertexAttribPointer(aPos, 3, gl.FLOAT, false, 0, 0);
      gl.drawArrays(gl.LINES, 0, mesh.vertexCount * 2);
    }}
  }}

  let dragging = false, btn = 0, lx = 0, ly = 0;
  canvas.addEventListener("contextmenu", e => e.preventDefault());
  canvas.addEventListener("mousedown", e => {{
    dragging = true; btn = e.button; lx = e.clientX; ly = e.clientY;
  }});
  window.addEventListener("mouseup", () => {{ dragging = false; }});
  window.addEventListener("mousemove", e => {{
    if (!dragging) return;
    const dx = e.clientX - lx, dy = e.clientY - ly;
    lx = e.clientX; ly = e.clientY;
    if (btn === 2) {{
      panX += dx * 0.0025;
      panY -= dy * 0.0025;
    }} else {{
      rotZ += dx * 0.009;
      rotX = Math.max(-Math.PI, Math.min(0.2, rotX + dy * 0.009));
    }}
    draw();
  }});
  canvas.addEventListener("wheel", e => {{
    e.preventDefault();
    dist = Math.max(0.65, Math.min(6.0, dist * (1.0 + e.deltaY * 0.001)));
    draw();
  }}, {{ passive: false }});
  window.addEventListener("resize", draw);
  draw();
}})();
</script>
</body>
</html>
"""
