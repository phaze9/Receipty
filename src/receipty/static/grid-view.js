// Receipts grid view: drag a tile anywhere to arrange it freely, or drag the
// corner handle to resize. Positions and sizes persist per receipt in
// localStorage. Dropping, resizing, or resetting a tile pushes the tiles it
// would overlap out of the way. Double-click the handle to reset a tile
// (size and position) back into the grid flow.
(() => {
  "use strict";
  const STORE_KEY = "tile-layout";
  const MIN = 112;
  const MAX = 640;
  const DRAG_THRESHOLD = 4; // px before a press becomes a move

  const grid = document.querySelector(".grid");
  if (!grid) return;

  const loadSizes = () => {
    try {
      return JSON.parse(localStorage.getItem(STORE_KEY)) || {};
    } catch {
      return {};
    }
  };
  const sizes = loadSizes();
  const saveSizes = () => {
    try {
      localStorage.setItem(STORE_KEY, JSON.stringify(sizes));
    } catch {
      /* storage unavailable (private mode etc.) — arranging still works for the session */
    }
  };

  // Width of one grid track plus the gap, so resized tiles span whole columns.
  const trackUnit = () => {
    const style = getComputedStyle(grid);
    const tracks = (style.gridTemplateColumns || "").split(" ").map(parseFloat).filter((n) => !isNaN(n));
    if (!tracks.length) return 0;
    const gap = parseFloat(style.columnGap) || 0;
    return tracks[0] + gap;
  };

  // A tile is "pinned" once its entry carries x/y: it leaves the grid flow and
  // sits at its saved spot. Entries without x/y stay in flow (resized only).
  const isPinned = (entry) => typeof entry.x === "number" && typeof entry.y === "number";

  // width/height are the applied content-box values (what style.width sets and
  // what --tile-h drives), so a saved entry re-renders pixel-identically.
  const applySize = (tile, width, height) => {
    tile.style.width = width + "px";
    tile.style.setProperty("--tile-h", height + "px");
    if (!tile.classList.contains("pinned")) {
      const unit = trackUnit();
      if (unit > 0) {
        tile.style.gridColumn = "span " + Math.max(1, Math.ceil(width / unit));
      }
    }
  };

  const applyEntry = (tile, entry) => {
    if (isPinned(entry)) {
      tile.classList.add("pinned");
      tile.style.position = "absolute";
      tile.style.left = entry.x + "px";
      tile.style.top = entry.y + "px";
      // A stale column span from an earlier resize could hijack placement of
      // the absolutely positioned tile.
      tile.style.gridColumn = "";
    }
    applySize(tile, entry.w, entry.h);
  };

  const clearEntry = (tile) => {
    tile.classList.remove("pinned");
    tile.style.position = "";
    tile.style.left = "";
    tile.style.top = "";
    tile.style.width = "";
    tile.style.height = "";
    tile.style.gridColumn = "";
    tile.style.removeProperty("--tile-h");
  };

  // Pinned tiles leave the flow, so the grid needs an explicit min-height to
  // keep them inside the section.
  const updateGridHeight = () => {
    let bottom = 0;
    grid.querySelectorAll(".grid-tile.pinned").forEach((tile) => {
      bottom = Math.max(bottom, tile.offsetTop + tile.offsetHeight);
    });
    grid.style.minHeight = bottom ? bottom + "px" : "";
  };

  // Keep pinned tiles inside the grid horizontally, even after a resize.
  const clampX = (tile, x) => Math.max(0, Math.min(x, grid.clientWidth - tile.offsetWidth));
  const reclampPinned = () => {
    let changed = false;
    grid.querySelectorAll(".grid-tile.pinned").forEach((tile) => {
      const entry = sizes[tile.dataset.receipt];
      if (!entry) return;
      const x = clampX(tile, entry.x);
      if (x !== entry.x) {
        entry.x = x;
        tile.style.left = x + "px";
        changed = true;
      }
    });
    if (changed) saveSizes();
  };
  window.addEventListener("resize", reclampPinned);

  // --- push-overlap resolution -------------------------------------------
  // Dropping, resizing, or resetting a tile pushes the tiles it would
  // overlap out of the way: each is moved to the nearest spot that clears
  // the tiles already placed — and pinned there. The moved tile keeps its
  // spot; other pinned tiles keep theirs unless the moved tile overlaps
  // them; flow tiles yield last, because a reflow (a tile leaving or
  // re-entering the flow) shifts them involuntarily.

  const rectOf = (tile) => ({ x: tile.offsetLeft, y: tile.offsetTop, w: tile.offsetWidth, h: tile.offsetHeight });
  const rectsOverlap = (a, b) =>
    a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

  // Nearest spot for `tile` that clears every obstacle rect, keeping the
  // grid gap and staying inside the grid horizontally. Candidates are the
  // four sides of every obstacle, nearest-center first. When nothing clears
  // (very tight grid), a fresh row below everything — which always clears.
  const spotAround = (tile, obstacles, gap) => {
    const tw = tile.offsetWidth;
    const th = tile.offsetHeight;
    const maxX = Math.max(0, grid.clientWidth - tw);
    const tr = rectOf(tile);
    const cx = tr.x + tw / 2;
    const cy = tr.y + th / 2;
    const candidates = [];
    for (const o of obstacles) {
      candidates.push(
        { x: o.x + o.w + gap, y: tr.y },
        { x: o.x - tw - gap, y: tr.y },
        { x: tr.x, y: o.y + o.h + gap },
        { x: tr.x, y: o.y - th - gap },
      );
    }
    const clears = (p) =>
      p.x >= 0 &&
      p.x <= maxX &&
      p.y >= 0 &&
      obstacles.every((o) => !rectsOverlap({ x: p.x, y: p.y, w: tw, h: th }, o));
    const centerDist = (p) => Math.abs(p.x + tw / 2 - cx) + Math.abs(p.y + th / 2 - cy);
    candidates.sort((a, b) => centerDist(a) - centerDist(b));
    for (const p of candidates) {
      if (clears(p)) return p;
    }
    const bottom = obstacles.reduce((m, o) => Math.max(m, o.y + o.h), 0);
    return { x: Math.min(Math.max(0, tr.x), maxX), y: bottom + gap };
  };

  // Returns true when at least one tile was pushed; the caller persists.
  // The moved tile keeps its spot. Everything else is settled in order of
  // intention: pinned tiles first (they are deliberate placements), flow
  // tiles last — a reflow (a tile leaving or re-entering the flow) shifts
  // flow tiles involuntarily, so they yield to the pinned tile in their way,
  // never the other way round. Tiles at rest are tracked as obstacles too,
  // so overlaps they take part in — a shifted flow tile against a pinned
  // one, say — are caught even though neither is the moved tile.
  const resolveOverlaps = (movedTile) => {
    const gap = parseFloat(getComputedStyle(grid).rowGap) || 8;
    // The moved tile's rect is tracked analytically like the pushed ones:
    // reading a tile mid-transition returns its start position, not the
    // spot it slides to.
    const fixed = [rectOf(movedTile)];
    const involved = new Set([movedTile]);
    const tiles = [...grid.querySelectorAll(".grid-tile")].filter(
      (t) => t.dataset.receipt && t !== movedTile,
    );
    tiles.sort(
      (a, b) =>
        (b.classList.contains("pinned") ? 1 : 0) - (a.classList.contains("pinned") ? 1 : 0),
    );
    let pushed = false;
    for (let pass = 0; pass < tiles.length + 3; pass++) {
      let movedAny = false;
      // Tiles at rest are read fresh every pass: pushing one takes it out
      // of the flow and reflows the tiles after it.
      const resting = [];
      const obstaclesOf = () => fixed.concat(resting);
      for (const tile of tiles) {
        if (involved.has(tile)) continue;
        const tr = rectOf(tile);
        if (!obstaclesOf().some((o) => rectsOverlap(o, tr))) {
          resting.push(tr);
          continue;
        }
        const spot = spotAround(tile, obstaclesOf(), gap);
        const w = tile.clientWidth;
        const h = tile.clientHeight;
        const tw = tile.offsetWidth;
        const th = tile.offsetHeight;
        sizes[tile.dataset.receipt] = { w, h, x: Math.round(spot.x), y: Math.round(spot.y) };
        fixed.push({ x: Math.round(spot.x), y: Math.round(spot.y), w: tw, h: th });
        if (tile.classList.contains("pinned")) {
          applyEntry(tile, sizes[tile.dataset.receipt]);
        } else {
          // Leave the flow at the current spot first so the CSS transition
          // slides the tile out of the way instead of jumping.
          tile.style.position = "absolute";
          tile.style.left = tr.x + "px";
          tile.style.top = tr.y + "px";
          tile.style.width = w + "px";
          tile.classList.add("pinned");
          void tile.offsetWidth; // flush the start position
          applyEntry(tile, sizes[tile.dataset.receipt]);
        }
        involved.add(tile);
        movedAny = true;
        pushed = true;
      }
      // Pushing a flow tile out of the grid reflows the ones after it —
      // including the moved tile when it is back in the flow (reset). Keep
      // settling until a full pass changes nothing.
      const nowMoved = rectOf(movedTile);
      const before = fixed[0];
      const shifted =
        nowMoved.x !== before.x ||
        nowMoved.y !== before.y ||
        nowMoved.w !== before.w ||
        nowMoved.h !== before.h;
      if (shifted) fixed[0] = nowMoved;
      if (!movedAny && !shifted) break;
    }
    return pushed;
  };

  // After a move, swallow the click that follows so the tile link does not
  // navigate. Time-boxed so a later real click is never eaten.
  const swallowNextClick = () => {
    const timer = setTimeout(cleanup, 300);
    function cleanup() {
      clearTimeout(timer);
      document.removeEventListener("click", swallow, true);
    }
    function swallow(event) {
      event.preventDefault();
      event.stopPropagation();
      cleanup();
    }
    document.addEventListener("click", swallow, true);
  };

  let dragging = false;
  // Native link/image drags and text selection would hijack the move gesture.
  grid.addEventListener("dragstart", (event) => {
    if (event.target.closest(".grid-tile")) event.preventDefault();
  });
  grid.addEventListener("selectstart", (event) => {
    if (dragging) event.preventDefault();
  });

  document.querySelectorAll(".grid-tile").forEach((tile) => {
    const id = tile.dataset.receipt;
    if (!id) return;
    const stored = sizes[id];
    if (stored && stored.w > 0 && stored.h > 0) {
      applyEntry(tile, stored);
    }

    // Move: press anywhere on the tile (except the resize handle) and drag.
    tile.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest(".grid-resize")) return;
      const startX = event.clientX;
      const startY = event.clientY;
      let moved = false;
      let dx = 0;
      let dy = 0;

      const onMove = (move) => {
        if (!moved) {
          if (Math.abs(move.clientX - startX) + Math.abs(move.clientY - startY) < DRAG_THRESHOLD) return;
          moved = true;
          dragging = true;
          tile.classList.add("dragging");
          window.getSelection().removeAllRanges();
        }
        dx = move.clientX - startX;
        dy = move.clientY - startY;
        tile.style.transform = "translate(" + dx + "px, " + dy + "px)";
      };
      const finish = (commit) => {
        document.removeEventListener("pointermove", onMove);
        document.removeEventListener("pointerup", onUp);
        document.removeEventListener("pointercancel", onCancel);
        dragging = false;
        tile.classList.remove("dragging");
        if (!moved || !commit) {
          tile.style.transform = "";
          return;
        }
        // Measure against the live grid rect (the transform is still applied)
        // so scrolling mid-drag cannot skew the saved position.
        const tileRect = tile.getBoundingClientRect();
        const gridRect = grid.getBoundingClientRect();
        const w = tile.clientWidth;
        const h = tile.clientHeight;
        tile.style.transform = "";
        sizes[id] = {
          x: clampX(tile, Math.max(0, Math.round(tileRect.left - gridRect.left))),
          y: Math.max(0, Math.round(tileRect.top - gridRect.top)),
          w,
          h,
        };
        // The dropped tile lands instantly (its transform is already gone);
        // only tiles pushed out of its way animate to their new spots.
        tile.style.transition = "none";
        applyEntry(tile, sizes[id]);
        void tile.offsetWidth;
        tile.style.transition = "";
        resolveOverlaps(tile);
        saveSizes();
        updateGridHeight();
        swallowNextClick();
      };
      const onUp = () => finish(true);
      const onCancel = () => finish(false);
      document.addEventListener("pointermove", onMove);
      document.addEventListener("pointerup", onUp);
      document.addEventListener("pointercancel", onCancel);
    });

    const handle = tile.querySelector(".grid-resize");
    if (!handle) return;

    handle.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      event.stopPropagation();
      handle.setPointerCapture(event.pointerId);
      const startX = event.clientX;
      const startY = event.clientY;
      const startWidth = tile.clientWidth;
      const startHeight = tile.clientHeight;
      let curWidth = startWidth;
      let curHeight = startHeight;
      tile.classList.add("resizing");
      const onMove = (move) => {
        curWidth = Math.min(MAX, Math.max(MIN, startWidth + move.clientX - startX));
        curHeight = Math.min(MAX, Math.max(MIN, startHeight + move.clientY - startY));
        applySize(tile, curWidth, curHeight);
      };
      const onUp = () => {
        handle.removeEventListener("pointermove", onMove);
        handle.removeEventListener("pointerup", onUp);
        handle.removeEventListener("pointercancel", onUp);
        tile.classList.remove("resizing");
        // Merge so a pinned tile keeps its x/y.
        sizes[id] = Object.assign({}, sizes[id], { w: curWidth, h: curHeight });
        resolveOverlaps(tile);
        saveSizes();
        updateGridHeight();
      };
      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", onUp);
      handle.addEventListener("pointercancel", onUp);
    });

    // Double-click the handle to reset a tile back into the grid flow.
    // It returns to its natural slot; tiles sitting in the way — and tiles
    // the reflow shifts onto them — are pushed out.
    handle.addEventListener("dblclick", (event) => {
      event.preventDefault();
      delete sizes[id];
      clearEntry(tile);
      resolveOverlaps(tile);
      saveSizes();
      updateGridHeight();
    });
  });

  updateGridHeight();
  reclampPinned();
})();