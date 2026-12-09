/**
 * PicVidFix Web: drawing helpers for the transparent overlay canvases that
 * sit on top of the photo (mask outlines and handles, the mask tint, the
 * analysis box and the white-balance sampling rectangle).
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
 * Draw a mask's outline and handles.
 *
 * Rectangle / ellipse:
 *   solid outline  = outer edge (no effect beyond it)
 *   dashed outline = where full strength begins (inside the feather band)
 *   handles        = center (move) and bottom-right corner (resize)
 * Linear:
 *   dashed line between the "Full" and "Fade" handles, with bars at each end
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {object} options
 * @param {number} options.width   Canvas width in canvas pixels.
 * @param {number} options.height  Canvas height in canvas pixels.
 * @param {number} options.ratio   Canvas pixels per CSS pixel.
 * @param {object} options.mask    A mask from mask-engine.js.
 * @param {boolean} [options.selected] Selected masks get handles and
 *        stronger lines; others are drawn as faint dotted outlines.
 */
export function drawMaskGuide(ctx, { width, height, ratio, mask, selected = true }) {
  ctx.save();
  ctx.globalAlpha = selected ? 1 : 0.55;

  if (mask.shape === "linear") {
    const full = [mask.x1 * width, mask.y1 * height];
    const fade = [mask.x2 * width, mask.y2 * height];
    strokeTwice(ctx, ratio, selected ? [8, 6] : [2, 4], () => {
      ctx.moveTo(fade[0], fade[1]);
      ctx.lineTo(full[0], full[1]);
    });
    // Short bars across each end mark where the transition starts and stops.
    const dx = full[0] - fade[0];
    const dy = full[1] - fade[1];
    const length = Math.max(1, Math.hypot(dx, dy));
    const px = (-dy / length) * 40 * ratio;
    const py = (dx / length) * 40 * ratio;
    for (const [x, y] of [full, fade]) {
      strokeTwice(ctx, ratio, [], () => {
        ctx.moveTo(x - px, y - py);
        ctx.lineTo(x + px, y + py);
      });
    }
    if (selected) {
      drawHandle(ctx, full, "Full", true, ratio);
      drawHandle(ctx, fade, "Fade", false, ratio);
    }
    ctx.restore();
    return;
  }

  const cx = mask.x * width;
  const cy = mask.y * height;
  const a = (mask.width * width) / 2;
  const b = (mask.height * height) / 2;
  const band = mask.feather * Math.min(a, b);
  const outline = (insetA, insetB) => {
    if (mask.shape === "ellipse") {
      ctx.ellipse(cx, cy, Math.max(0.5, insetA), Math.max(0.5, insetB), 0, 0, Math.PI * 2);
    } else {
      ctx.rect(cx - insetA, cy - insetB, 2 * insetA, 2 * insetB);
    }
  };
  strokeTwice(ctx, ratio, selected ? [] : [2, 4], () => outline(a, b));
  if (selected && band > 0.5) {
    strokeTwice(ctx, ratio, [6, 5], () => outline(a - band, b - band));
  }
  if (selected) {
    drawHandle(ctx, [cx, cy], "", true, ratio);
    drawSquareHandle(ctx, [Math.min(width, cx + a), Math.min(height, cy + b)], ratio);
  }
  ctx.restore();
}

/** Stroke a path dark-then-white so it is visible on any photo. */
function strokeTwice(ctx, ratio, dash, buildPath) {
  ctx.setLineDash(dash.map((n) => n * ratio));
  ctx.beginPath();
  buildPath();
  ctx.strokeStyle = "rgba(0, 0, 0, 0.6)";
  ctx.lineWidth = 3.5 * ratio;
  ctx.stroke();
  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 1.6 * ratio;
  ctx.stroke();
  ctx.setLineDash([]);
}

/** One round handle, optionally labeled. Filled = full effect / move. */
function drawHandle(ctx, [x, y], label, filled, ratio) {
  ctx.beginPath();
  ctx.arc(x, y, 11 * ratio, 0, Math.PI * 2);
  ctx.fillStyle = filled ? ACCENT : DARK;
  ctx.fill();
  ctx.lineWidth = 2.5 * ratio;
  ctx.strokeStyle = "#ffffff";
  ctx.stroke();
  if (!label) return;
  ctx.font = "600 " + Math.round(12 * ratio) + "px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.fillStyle = "#ffffff";
  ctx.shadowColor = "rgba(0,0,0,0.85)";
  ctx.shadowBlur = 4 * ratio;
  ctx.fillText(label, x, y - 18 * ratio);
  ctx.shadowBlur = 0;
}

/** Square handle used for resizing. */
function drawSquareHandle(ctx, [x, y], ratio) {
  const half = 9 * ratio;
  ctx.fillStyle = "#ffffff";
  ctx.strokeStyle = DARK;
  ctx.lineWidth = 2 * ratio;
  ctx.fillRect(x - half, y - half, 2 * half, 2 * half);
  ctx.strokeRect(x - half, y - half, 2 * half, 2 * half);
}

/**
 * Tint the photo where a mask has effect, so feathered edges are easy to
 * judge. Stronger red means a stronger effect.
 *
 * @param {CanvasRenderingContext2D} ctx
 * @param {Float32Array} weights One 0..1 weight per canvas pixel.
 * @param {number} width
 * @param {number} height
 */
export function drawMaskTint(ctx, weights, width, height) {
  const image = ctx.createImageData(width, height);
  const data = image.data;
  for (let n = 0; n < weights.length; n++) {
    const i = n * 4;
    data[i] = 255;
    data[i + 1] = 40;
    data[i + 2] = 80;
    data[i + 3] = Math.round(weights[n] * 150);
  }
  ctx.putImageData(image, 0, 0);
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
