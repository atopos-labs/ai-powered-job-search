import { useEffect, useRef } from 'react';
import { useMantineTheme } from '@mantine/core';

// The paths illustrate the search plan. Their number and motion never represent posting counts.
const strands = 33;
const clamp = (value, min, max) => Math.min(max, Math.max(min, value));

function traceY(x, strand) {
  const offset = (strand - (strands - 1) / 2) / ((strands - 1) / 2);
  const narrow = Math.exp(-((x - .65) ** 2) / .022);
  const twist = Math.sin(x * Math.PI * 2 - .42);
  return .52 + offset * (.27 - .245 * narrow) * twist
    - .105 * Math.sin((x - .22) * 2 * Math.PI)
    + .12 * offset * Math.sin(x * 1.7 * Math.PI + offset * 2.2);
}

function drawSignal(canvas, position, pulse, artwork) {
  const { width, height } = canvas.getBoundingClientRect();
  if (width < 1 || height < 1) return;
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  const context = canvas.getContext('2d');
  if (!context) return;
  context.setTransform(ratio, 0, 0, ratio, 0, 0);
  context.clearRect(0, 0, width, height);
  const at = (x, row) => traceY(x, row) * height;
  for (let row = 0; row < strands; row++) {
    const highlight = row % 4 === 0;
    context.strokeStyle = highlight ? (artwork?.[1] ?? '#c4eedc') : (artwork?.[3] ?? 'rgba(157,222,195,.65)');
    context.globalAlpha = artwork && !highlight ? .65 : 1;
    context.lineWidth = row % 4 === 0 ? 1.25 : .85;
    context.beginPath();
    for (let i = 0; i <= 100; i++) {
      const x = i / 100;
      if (i === 0) context.moveTo(0, at(x, row));
      else context.lineTo(x * width, at(x, row));
    }
    context.stroke();
  }
  context.globalAlpha = 1;
  const centerX = width * position, centerY = at(position, 16);
  const ys = Array.from({ length: strands }, (_, i) => at(position, i));
  const ry = Math.max(21, centerY - Math.min(...ys), Math.max(...ys) - centerY) + 9;
  const rx = Math.min(18, width * .037);
  context.beginPath(); context.ellipse(centerX, centerY, rx, ry, -.12, 0, Math.PI * 2);
  context.strokeStyle = '#ffda72'; context.lineWidth = 1.8; context.stroke();
  context.beginPath(); context.moveTo(centerX, centerY + ry + 6);
  context.lineTo(centerX, Math.min(height - 12, centerY + ry + 23));
  context.strokeStyle = '#ffcf57'; context.lineWidth = 1; context.stroke();
  for (let row = 0; row < strands; row += 4) {
    context.fillStyle = '#ffe6a0';
    context.beginPath(); context.arc(centerX, at(position, row), 2, 0, 2 * Math.PI); context.fill();
  }
  if (pulse < 1) {
    const x = position - .17 + pulse * .34;
    context.globalAlpha = Math.sin(pulse * Math.PI);
    for (let row = 0; row < strands; row += 4) {
      context.fillStyle = '#fff'; context.beginPath(); context.arc(x * width, at(x, row), 2.4, 0, 2 * Math.PI); context.fill();
    }
    context.globalAlpha = 1;
  }
}

export default function SignalDiagram({ position, className, paused = false }) {
  const { workspaceArtwork } = useMantineTheme().other;
  const canvas = useRef(null);
  const last = useRef(null);
  useEffect(() => {
    const element = canvas.current;
    if (!element) return;
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)');
    const start = performance.now(), target = position;
    const from = last.current ?? target - .13;
    let frame;
    function paint(now) {
      const t = paused || reduce.matches ? 1 : clamp((now - start) / 760, 0, 1);
      last.current = from + (target - from) * (1 - (1 - t) ** 3);
      drawSignal(element, last.current, t, workspaceArtwork);
      if (t < 1) frame = requestAnimationFrame(paint);
    }
    paint(start);
    const resize = new ResizeObserver(() => drawSignal(element, last.current, 1, workspaceArtwork));
    resize.observe(element);
    return () => { resize.disconnect(); cancelAnimationFrame(frame); };
  }, [position, paused, workspaceArtwork]);
  return <canvas className={className} ref={canvas} aria-hidden="true" />;
}
