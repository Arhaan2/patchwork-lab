"use strict";

function readRepair(recording) {
  const frames = recording.frames;
  const inspections = frames.filter(frame => frame.kind === "inspect");
  const report = frames[0].data;
  const owner = inspections.at(-1)?.data;
  const previewIndex = frames.findIndex(frame => frame.kind === "verify" && frame.data.fixture);
  const patchIndex = frames.findIndex(frame => frame.kind === "patch");
  const verdictIndex = frames.findIndex(frame => frame.kind === "verify" && Object.hasOwn(frame.data, "checks"));
  const inspectEnd = frames.indexOf(inspections.at(-1));
  if (!owner?.source || report.family !== "retention" || previewIndex < 0 || patchIndex < 0 || verdictIndex < 0) return;
  const preview = frames[previewIndex].data;
  const verdict = frames[verdictIndex].data;
  const operation = source => source.match(/return\s+(min|max)\(/)[1];
  const before = operation(owner.source);
  const after = operation(frames[patchIndex].data.source);
  const parameter = owner.contract.parameter;
  function stage(index) {
    if (index >= verdictIndex) return 3;
    if (index >= patchIndex) return 2;
    return index === 0 ? 0 : 1;
  }

  function caption(index) {
    const frame = frames[index], record = frame.data;
    if (index === 0) return ["The retention check failed", `The export returned ${report.actual} days for a ${report.fixture.requested_days}-day request.`];
    if (index === inspectEnd) return ["Find the shared policy", `${record.component} uses ${before} to make ${parameter} days a floor. The contract calls for a cap.`];
    if (frame.kind === "inspect") return ["Trace the owner", `${record.component} points to ${record.parent}. Follow that record.`];
    if (index === previewIndex) return ["Preview the correction", `With the corrected bound, the reported fixture returns ${preview.actual} days. The shared source still needs the patch.`];
    if (index === patchIndex) return ["Patch the shared rule", `Change ${before} to ${after} in ${frame.detail} so ${parameter} days is the cap.`];
    return [verdict.passed ? "The repair passed" : "The repair failed", `${verdict.checks} contract and preservation checks ran. ${verdict.failures} failed.`];
  }

  let traced = 0;
  const moments = frames.map((frame, index) => {
    if (frame.kind === "inspect") traced++;
    const [title, description] = caption(index);
    const corrected = index >= previewIndex;
    return {
      title, description, traced, stage: stage(index),
      actual: corrected ? preview.actual : report.actual,
      resultLabel: index === verdictIndex && verdict.passed ? "Verified result" : corrected ? "Preview result" : "Returned",
      correct: corrected && preview.passed && (index !== verdictIndex || verdict.passed),
      policyLabel: index >= patchIndex ? "Policy · " + after : index >= inspectEnd ? "Policy · " + before : "Shared policy",
    };
  });
  return {inspections, report, moments, stops: [0, inspectEnd, patchIndex, verdictIndex]};
}

function startPreview(recording) {
  if (!recording?.frames?.length) return;
  const trace = readRepair(recording);
  if (!trace) return;
  const {inspections, report, moments, stops} = trace;
  const {frames} = recording;
  const $ = id => document.getElementById(id);
  const player = $("player");
  const canvas = $("map");
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const nav = $("landmarks");
  const buttons = [...nav.querySelectorAll("button")];
  const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let current = 0, playing = false, timer = null, drawing = null;
  let marker = 0, lastHeight = -1, lastEvent = -1;

  const colors = {
    floor: "#e2e8d8", grid: "#cbd5c2", untraced: "#8b9b86", ink: "#1c4936", bright: "#c7e77b",
    page: "#f6f7ee", soft: "#d7dfcb", side: "#a7b89d", shadow: "#cad3bd", fail: "#a04428",
  };

  function polygon(points, fill, stroke, width = 1) {
    ctx.beginPath();
    points.forEach(([x,y], i) => i ? ctx.lineTo(x,y) : ctx.moveTo(x,y));
    ctx.closePath();
    ctx.fillStyle = fill;
    ctx.fill();
    if (stroke) {
      ctx.strokeStyle = stroke;
      ctx.lineWidth = width;
      ctx.stroke();
    }
  }

  // Draw a small stack of source records in an oblique projection. Only the
  // eight inspected records form the main path. Smaller stacks are siblings
  // named by the corresponding inspection, never additional agent actions.
  function file(x, y, size, layers, style) {
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(size, size);
    const outline = style.ghost ? "#9bab93" : style.visited ? colors.ink : "#687f64";
    polygon([[-25,1],[2,-13],[31,1],[4,16]], colors.shadow);
    for (let i = 0; i < layers; i++) {
      ctx.save();
      ctx.translate(0, -i * 3.3);
      polygon([[-26,-2],[0,-15],[26,-2],[0,12]], style.ghost ? "#d9e1d1" : colors.page, outline, 1.25);
      polygon([[-26,-2],[0,12],[0,14],[-26,0]], style.ghost ? "#c1ceb7" : colors.side, outline, .8);
      polygon([[0,12],[26,-2],[26,0],[0,14]], style.ghost ? "#ccd5c3" : "#d9e2cd", outline, .8);
      if (i === layers - 1) {
        const fill = style.failed ? "#f6b598" : style.active ? colors.bright : style.visited ? "#d4e8ae" : style.ghost ? "#d9e1d1" : colors.page;
        polygon([[-25,-3],[-3,-14],[2,-14],[25,-3],[0,10]], fill, outline, 1.05);
        ctx.strokeStyle = outline;
        ctx.lineWidth = style.ghost ? 1 : 1.45;
        ctx.beginPath();
        [[-13,-3,-2,-8],[-7,0,6,-6],[-1,3,7,-1]].forEach(([a,b,c,d]) => {ctx.moveTo(a,b);ctx.lineTo(c,d);});
        ctx.stroke();
      }
      ctx.restore();
    }
    ctx.restore();
  }

  function line(a, b, stroke, width, dash = []) {
    ctx.beginPath();
    ctx.setLineDash(dash);
    ctx.strokeStyle = stroke;
    ctx.lineWidth = width;
    ctx.moveTo(a.x,a.y);
    ctx.lineTo(b.x,b.y);
    ctx.stroke();
    ctx.setLineDash([]);
  }

  function draw() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const pixels = [Math.round(w * ratio), Math.round(h * ratio)];
    if (canvas.width !== pixels[0] || canvas.height !== pixels[1]) {
      [canvas.width, canvas.height] = pixels;
    }
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    ctx.fillStyle = colors.floor;
    ctx.fillRect(0, 0, w, h);
    const size = Math.min(1.35, w / 510);
    const margin = Math.max(30, w * .079);
    const count = inspections.length;
    const gap = (w - 2 * margin) / (count - 1);
    const rise = Math.min(18, gap * .23);
    const route = inspections.map((frame, i) => ({
      x: margin + i * gap,
      y: h * .62 - (i % 2 ? rise : 0) - i * h * .018,
      record: frame.data,
    }));
    // Sparse grid anchors the paper stacks without competing with the trail.
    const pitch = Math.max(16, size * 22);
    ctx.fillStyle = colors.grid;
    for (let i = 0; i < w / pitch + 1; i++) {
      for (let j = 0; j < h / pitch; j++) {
        ctx.fillRect(i * pitch + (j % 2 ? pitch / 2 : 0), j * pitch + 6, 1, 1);
      }
    }
    const siblings = [];
    for (let i = 1; i < count; i++) {
      const here = route[i], child = route[i-1];
      const others = here.record.children.filter(id => id !== child.record.component);
      others.forEach((id, j) => {
        const direction = i % 2 ? -1 : 1;
        const branch = {x: here.x - (j + .75) * gap * .27, y: here.y + direction * (25 + j * 9) * size};
        line(here, branch, "#aebda5", 1, [2,3]);
        siblings.push({...branch, ghost: true});
      });
    }
    const visible = Math.max(0, moments[current].traced - 1);
    for (let i = 1; i < count; i++) {
      const on = i <= visible;
      line(route[i-1], route[i], on ? colors.ink : colors.untraced, on ? Math.max(2, 2.5 * size) : 1.4, on ? [] : [3,4]);
    }
    const drawable = siblings.concat(route.map((point, i) => ({...point, i}))).sort((a,b) => a.y - b.y);
    for (const tile of drawable) {
      const ghost = Boolean(tile.ghost);
      const active = !ghost && tile.i === visible;
      file(tile.x, tile.y, size * (ghost ? .48 : active ? 1.05 : .92), ghost ? 1 : tile.i === count - 1 ? 4 : 2, {
        ghost, active, visited: !ghost && tile.i <= visible, failed: current === 0 && active,
      });
    }

    const lo = Math.floor(marker), hi = Math.min(count - 1,lo + 1), mix = marker - lo;
    const px = route[lo].x * (1-mix) + route[hi].x * mix;
    const py = route[lo].y * (1-mix) + route[hi].y * mix - size * (hi === count-1 ? 32 : 25);
    const lamp = current === 0 ? colors.fail : colors.ink;
    polygon([[px-4.8,py-4.5],[px+4.8,py-4.5],[px,py+2]], lamp);

    ctx.fillStyle = "#38543e";
    ctx.font = '550 12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
    ctx.textBaseline = "alphabetic";
    ctx.textAlign = "left";
    ctx.fillText("Export", Math.max(8, route[0].x - 20), Math.min(h - 9, route[0].y + size * 20 + 15));
    ctx.textAlign = "right";
    const end = route.at(-1);
    ctx.fillText(moments[current].policyLabel, Math.min(w-8, end.x + 24), Math.min(h - 9, end.y + size * 20 + 15));
  }

  function shiftMarker() {
    const destination = Math.max(0, moments[current].traced - 1);
    cancelAnimationFrame(drawing);
    if (motion.matches || destination === marker) {
      marker = destination; draw(); return;
    }
    const start = performance.now(), from = marker;
    function tick(now) {
      const t = Math.min(1,(now-start)/340);
      marker = from + (destination - from) * (1 - (1-t)**3);
      draw();
      if (t < 1) drawing = requestAnimationFrame(tick);
    }
    drawing = requestAnimationFrame(tick);
  }

  function notify(force = false) {
    if (window.parent === window) return;
    const height = Math.ceil(player.getBoundingClientRect().height);
    if (height <= 0 || (!force && height === lastHeight && current === lastEvent)) return;
    lastHeight = height;
    lastEvent = current;
    // The payload is solely the public event number and rendered height.
    window.parent.postMessage({type: "evalsim:patchwork-preview", height, event: current + 1}, "*");
  }

  function render(index, announce = true) {
    current = index;
    const moment = moments[index];
    $("event-title").textContent = moment.title;
    $("description").textContent = moment.description;
    $("position").textContent = `Event ${index + 1} of ${frames.length}`;
    $("traced").firstChild.nodeValue = moment.traced + " ";
    $("actual").firstChild.nodeValue = moment.actual + " ";
    $("result-label").textContent = moment.resultLabel;
    player.toggleAttribute("data-correct", moment.correct);
    $("previous").disabled = index === 0;
    $("next").disabled = index === frames.length - 1;
    $("play-label").textContent = playing ? "Pause" : index === frames.length - 1 ? "Replay" : "Play";
    $("play").toggleAttribute("data-playing", playing);
    buttons.forEach((button, i) => {
      if (i === moment.stage) button.setAttribute("aria-current","step");
      else button.removeAttribute("aria-current");
    });
    shiftMarker();
    notify();
    if (announce) $("announcement").textContent = `${$("position").textContent}. ${moment.title}. ${moment.description}`;
  }

  function stop() {
    playing = false;
    clearTimeout(timer);
  }
  function schedule() {
    clearTimeout(timer);
    timer = setTimeout(() => {
      const next = current + 1;
      if (next === frames.length - 1) stop();
      render(next, !playing);
      if (playing) schedule();
    }, current > 0 && current < stops[1] ? 930 : 2200);
  }
  function go(index) { stop(); render(index); }
  buttons.forEach((button, i) => button.addEventListener("click", () => go(stops[i])));
  $("previous").addEventListener("click", () => {
    go(Math.max(0,current-1));
    if ($("previous").disabled) $("next").focus({preventScroll:true});
  });
  $("next").addEventListener("click", () => {
    go(Math.min(frames.length-1,current+1));
    if ($("next").disabled) $("previous").focus({preventScroll:true});
  });
  $("play").addEventListener("click", () => {
    if (playing) { stop(); render(current, false); return; }
    playing = true;
    render(current === frames.length - 1 ? 0 : current, false);
    schedule();
  });
  function suspend() {
    if (playing) { stop(); render(current, false); }
  }
  document.addEventListener("visibilitychange", () => { if (document.hidden) suspend(); });
  window.addEventListener("pagehide", suspend);
  motion.addEventListener("change", shiftMarker);
  window.addEventListener("message", event => {
    if (event.source === window.parent && event.data?.type === "evalsim:patchwork-preview:request") notify(true);
  });
  $("requested").firstChild.nodeValue = report.fixture.requested_days + " ";
  $("seed").textContent = "Seed " + recording.seed;
  $("traced").querySelector("small").textContent = "of " + inspections.length;
  $("live-scene").hidden = false;
  $("poster").hidden = true;
  nav.hidden = false;
  $("controls").hidden = false;
  render(0, false);
  new ResizeObserver(() => {draw(); notify();}).observe(player);
  new ResizeObserver(draw).observe(canvas);
}

if (typeof module !== "undefined" && module.exports) module.exports = {readRepair};
else startPreview(window.PATCHWORK_REPLAY);
