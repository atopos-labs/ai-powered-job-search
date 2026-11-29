const TAU = Math.PI * 2;
const slices = 48;
const stages = { collect: .78, gate: 1.12, audit: .94, agent: 1.35, finalize: .68 };
const forestSkin = {
  bands: [[64, 184, 153], [149, 230, 201], [42, 153, 140]],
  light: '#ebffe6',
  highlight: 'rgba(215,255,231,.64)',
  detail: 'rgba(152,221,195,.36)',
};

// Project the bands, collar and travelling lights through the same oblique camera.
// Depth sorting lets the near wall of the gold collar actually cross in front of the flow.
export function drawSearchFlow(ctx, w, h, time, progress, stage, skin = forestSkin) {
  const radius = Math.min(h * .255, w * .095);
  const project = (u, angle, distance) => {
    const z = Math.cos(angle) * distance;
    const scale = 1 / (1 - z / (w * 2.8));
    const axis = h * (.055 * Math.cos(u * TAU) - .085 * Math.sin(u * TAU));
    return {
      x: w / 2 + ((u - .5) * w + z * .43) * scale,
      y: h / 2 + (axis + Math.sin(angle) * distance - z * .13) * scale,
      z,
    };
  };
  const pitch = stages[stage] ?? 1;
  const surface = (u, band, offset) => {
    const angle = band * TAU / 3 + u * TAU * pitch - time * .53 + offset;
    return project(u, angle, radius * (1 + .15 * Math.cos(u * TAU - .55)));
  };
  const pieces = [];
  const panel = (corners, color, lines, ink, lineWidth) => {
    const depth = corners.reduce((sum, p) => sum + p.z, 0) / corners.length;
    pieces.push({ depth, corners, color, lines, ink, lineWidth });
  };
  for (let band = 0; band < 3; band++) {
    const offsets = [-.52, -.28, 0, .28, .52];
    let left;
    for (let i = 0; i <= slices; i++) {
      const u = -.14 + 1.28 * i / slices;
      const right = offsets.map(offset => surface(u, band, offset));
      if (left) {
        const light = .58 + .36 * (right[2].z / radius + 1) / 2;
        const color = 'rgb(' + skin.bands[band].map(c => Math.round(c * light)).join(',') + ')';
        const lines = [0, 1, 3].map(j => [left[j], right[j]]);
        panel([left[0], right[0], right[4], left[4]], color, lines,
          right[2].z > 0 ? skin.highlight : skin.detail, .75);
      }
      left = right;
    }
    for (let i = 0; i < 3; i++) {
      const u = ((time * .095 + i / 3 + band * .113) % 1.18) - .09;
      const p = surface(u, band, -.28);
      pieces.push({ depth: p.z + 1.5, light: p });
    }
  }
  if (progress != null) {
    const u = .08 + .84 * progress;
    const r = radius * 1.48;
    const halfWidth = Math.min(4, w * .012) / w;
    for (let j = 0; j < 64; j++) {
      const angle = TAU * j / 64;
      const next = TAU * (j + 1) / 64;
      const a = project(u - halfWidth, angle, r);
      const b = project(u - halfWidth, next, r);
      const c = project(u + halfWidth, next, r);
      const d = project(u + halfWidth, angle, r);
      const lit = (1 + Math.cos(angle + .85)) / 2;
      const color = `rgb(${Math.round(138 + 117 * lit)},${Math.round(93 + 122 * lit)},${Math.round(39 + 92 * lit)})`;
      panel([a, b, c, d], color, [[a, b], [d, c]], '#ffe5a1', .8);
    }
  }
  ctx.clearRect(0, 0, w, h);
  ctx.lineJoin = 'round';
  pieces.sort((a, b) => a.depth - b.depth);
  for (const piece of pieces) {
    if (piece.light) {
      const { x, y, z } = piece.light;
      const size = z > 0 ? 2 : 1.25;
      ctx.globalAlpha = .22;
      ctx.fillStyle = skin === forestSkin ? '#c9ffde' : skin.light;
      ctx.beginPath(); ctx.arc(x, y, size * 2.4, 0, TAU); ctx.fill();
      ctx.globalAlpha = 1;
      ctx.fillStyle = skin.light;
      ctx.beginPath(); ctx.arc(x, y, size, 0, TAU); ctx.fill();
      continue;
    }
    ctx.beginPath();
    ctx.moveTo(piece.corners[0].x, piece.corners[0].y);
    for (const p of piece.corners.slice(1)) ctx.lineTo(p.x, p.y);
    ctx.closePath();
    ctx.fillStyle = piece.color;
    ctx.fill();
    // Cover subpixel seams between adjacent faces without leaving a dark mesh.
    ctx.strokeStyle = piece.color;
    ctx.lineWidth = .65;
    ctx.stroke();
    ctx.beginPath();
    for (const [a, b] of piece.lines) {
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
    }
    ctx.strokeStyle = piece.ink;
    ctx.lineWidth = piece.lineWidth;
    ctx.stroke();
  }
}
