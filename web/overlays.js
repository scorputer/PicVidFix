/**
 * PicVidFix Web: drawing helpers for the transparent overlay canvases that
 * sit on top of the photo (gradient handles, analysis box, white-balance
 * sampling rectangle).
 *
 * WHY SIZES ARE SCALED
 * --------------------
 * An overlay canvas has the same pixel size as the preview image (often
 * about 1150 pixels wide), but on a phone it may be displayed only 360 CSS
 * pixels wide. A 10-pixel handle would then appear about 3 pixels wide:
 * too small to see or touch. Each function therefore receives `ratio`, the
 * number of canvas pixels per on-screen CSS pixel, and multiplies its sizes
 * by it so handles and lines look the same size on every screen.
 *
 * Overlays only ever draw guides; they never change the photo itself.
 */

/** Brand colors shared with styles.css. */
const ACCENT = "#7ce8c0";
const DARK = "#0b1118";

/**
 * Canvas pixels per CSS pixel for an on-screen canvas.
 * @param {HTMLCanvasElement} canvas
 * @returns {number} At least a tiny positive number, never 0 or NaN.
 */
export function canvasPixelRatio(canvas) {
  const cssWidth = canvas.getBoundingClientRect().width;
  if (!cssWidth) return 1;
  return Math.max(0.01, canvas.width / cssWidth);
}

/**
 * Draw the regional-gradient guide line and its two draggable handles.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {object} options
 * @param {number} options.width   Canvas width in canvas pixels.
 * @param {number} options.height  Canvas height in canvas pixels.
 * @param {number} options.ratio   Canvas pixels per CSS pixel.
 * @param {string} options.type    "linear" or "radial".
 * @param {{x: number, y: number}} options.full  Full-effect handle (0..1).
 * @param {{x: number, y: number}} options.zero  No-effect handle (0..1).
 */
export function drawGradientGuide(ctx, { width, height, ratio, type, full, zero }) {
  const f = [full.x * width, full.y * height];
  const z = [zero.x * width, zero.y * height];
  ctx.clearRect(0, 0, width, height);
  ctx.save();

  // Dashed guide line joining the two handles.
  ctx.lineWidth = 2 * ratio;
  ctx.strokeStyle = "rgba(255,255,255,0.9)";
  ctx.setLineDash([8 * ratio, 6 * ratio]);
  ctx.beginPath();
  ctx.moveTo(z[0], z[1]);
  ctx.lineTo(f[0], f[1]);
  ctx.stroke();
  ctx.setLineDash([]);

  if (type === "radial") {
    // A circle shows where the radial effect fades out completely.
    ctx.strokeStyle = "rgba(255,255,255,0.55)";
    ctx.beginPath();
    ctx.arc(f[0], f[1], Math.hypot(f[0] - z[0], f[1] - z[1]), 0, Math.PI * 2);
    ctx.stroke();
  } else {
    // Short perpendicular bars mark the start and end of the transition.
    const dx = f[0] - z[0];
    const dy = f[1] - z[1];
    const length = Math.max(1, Math.hypot(dx, dy));
    const px = (-dy / length) * 40 * ratio;
    const py = (dx / length) * 40 * ratio;
    ctx.strokeStyle = "rgba(255,255,255,0.65)";
    for (const [x, y] of [z, f]) {
      ctx.beginPath();
      ctx.moveTo(x - px, y - py);
      ctx.lineTo(x + px, y + py);
      ctx.stroke();
    }
  }

  drawHandle(ctx, f, "Full", true, ratio);
  drawHandle(ctx, z, "Fade", false, ratio);
  ctx.restore();
}

/** One round, labeled handle. Filled = full effect, hollow = fade. */
function drawHandle(ctx, [x, y], label, filled, ratio) {
  ctx.beginPath();
  ctx.arc(x, y, 11 * ratio, 0, Math.PI * 2);
  ctx.fillStyle = filled ? ACCENT : DARK;
  ctx.fill();
  ctx.lineWidth = 2.5 * ratio;
  ctx.strokeStyle = "#ffffff";
  ctx.stroke();

  ctx.font = "600 " + Math.round(12 * ratio) + "px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.fillStyle = "#ffffff";
  ctx.shadowColor = "rgba(0,0,0,0.85)";
  ctx.shadowBlur = 4 * ratio;
  ctx.fillText(label, x, y - 18 * ratio);
  ctx.shadowBlur = 0;
}

/**
 * Draw the analysis bounding box with corner markers.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {object} options
 * @param {number} options.width   Canvas width.
 * @param {number} options.height  Canvas height.
 * @param {number} options.ratio   Canvas pixels per CSS pixel.
 * @param {{x: number, y: number, width: number, height: number}|null} options.box
 *        Box in canvas pixels, or null to just clear the canvas.
 */
export function drawRegionBox(ctx, { width, height, ratio, box }) {
  ctx.clearRect(0, 0, width, height);
  if (!box) return;
  ctx.save();
  ctx.fillStyle = "rgba(124, 232, 192, 0.12)";
  ctx.fillRect(box.x, box.y, box.width, box.height);
  // A dark outline under a bright line keeps the box visible on any photo.
  ctx.strokeStyle = DARK;
  ctx.lineWidth = 4 * ratio;
  ctx.strokeRect(box.x, box.y, box.width, box.height);
  ctx.strokeStyle = ACCENT;
  ctx.lineWidth = 2 * ratio;
  ctx.strokeRect(box.x, box.y, box.width, box.height);

  ctx.fillStyle = ACCENT;
  ctx.strokeStyle = DARK;
  ctx.lineWidth = 1.5 * ratio;
  for (const [x, y] of [
    [box.x, box.y], [box.x + box.width, box.y],
    [box.x + box.width, box.y + box.height], [box.x, box.y + box.height]
  ]) {
    ctx.beginPath();
    ctx.arc(x, y, 5 * ratio, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }
  ctx.restore();
}

/**
 * Draw the rectangle being dragged while sampling a neutral (white or gray)
 * patch for white balance.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {object} options
 * @param {number} options.width
 * @param {number} options.height
 * @param {number} options.ratio
 * @param {number[]|null} options.rect  [x1, y1, x2, y2] in canvas pixels.
 */
export function drawPatchRect(ctx, { width, height, ratio, rect }) {
  ctx.clearRect(0, 0, width, height);
  if (!rect) return;
  const [x1, y1, x2, y2] = rect;
  ctx.save();
  ctx.setLineDash([6 * ratio, 4 * ratio]);
  ctx.strokeStyle = DARK;
  ctx.lineWidth = 4 * ratio;
  ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 2 * ratio;
  ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
  ctx.restore();
}
