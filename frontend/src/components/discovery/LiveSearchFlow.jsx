import { useEffect, useRef } from 'react';
import { useMantineTheme } from '@mantine/core';
import { drawSearchFlow } from './drawSearchFlow';

export default function LiveSearchFlow({ percent, stage, paused }) {
  const { workspaceArtwork } = useMantineTheme().other;
  const canvas = useRef(null);
  const scene = useRef({ percent, stage, paused });
  const refresh = useRef(null);

  useEffect(() => {
    scene.current = { percent, stage, paused };
    refresh.current?.();
  }, [percent, stage, paused]);

  useEffect(() => {
    const element = canvas.current;
    const ctx = element.getContext('2d');
    if (!ctx) return;
    const skin = workspaceArtwork && {
      bands: [4, 3, 5].map(index => workspaceArtwork[index].slice(1).match(/../g).map(channel => Number.parseInt(channel, 16))),
      light: workspaceArtwork[0],
      highlight: workspaceArtwork[1] + 'a3',
      detail: workspaceArtwork[3] + '5c',
    };
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let visible = false;
    let width = 0, height = 0, frame = 0, lastPaint = 0, time = 0;
    let displayed = null;
    const moving = () => visible && !document.hidden && !motion.matches && !scene.current.paused;
    function paint(delta) {
      const { percent: value, stage: step } = scene.current;
      const target = value == null ? null : value / 100;
      if (target == null || displayed == null || !moving()) displayed = target;
      else displayed += (target - displayed) * (1 - Math.exp(-delta * 8));
      drawSearchFlow(ctx, width, height, time, displayed, step, skin);
    }
    function tick(now) {
      if (!moving()) return;
      if (now - lastPaint >= 1000 / 30 - 1) {
        const delta = Math.min((now - lastPaint) / 1000, .1);
        time += delta;
        lastPaint = now;
        paint(delta);
      }
      frame = requestAnimationFrame(tick);
    }
    function sync() {
      cancelAnimationFrame(frame);
      if (!width || !height || document.hidden || !visible) return;
      paint(0);
      lastPaint = performance.now();
      if (moving()) frame = requestAnimationFrame(tick);
    }
    const resize = new ResizeObserver(([entry]) => {
      ({ width, height } = entry.contentRect);
      if (!width || !height) return;
      const scale = Math.min(window.devicePixelRatio || 1, 2);
      element.width = Math.round(width * scale);
      element.height = Math.round(height * scale);
      ctx.setTransform(element.width / width, 0, 0, element.height / height, 0, 0);
      sync();
    });
    const intersection = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      sync();
    });
    resize.observe(element);
    intersection.observe(element);
    motion.addEventListener('change', sync);
    document.addEventListener('visibilitychange', sync);
    refresh.current = sync;
    return () => {
      refresh.current = null;
      cancelAnimationFrame(frame);
      resize.disconnect();
      intersection.disconnect();
      motion.removeEventListener('change', sync);
      document.removeEventListener('visibilitychange', sync);
    };
  }, [workspaceArtwork]);
  return <canvas ref={canvas} className="search-live-signal" aria-hidden="true" />;
}
