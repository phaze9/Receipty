// Receipts grid view: drag a tile anywhere to arrange it freely, or drag the
// corner handle to resize. Positions and sizes persist per receipt in
// localStorage. Double-click the handle to reset a tile (size and position).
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
        saveSizes();
        applyEntry(tile, sizes[id]);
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
        saveSizes();
        updateGridHeight();
      };
      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", onUp);
      handle.addEventListener("pointercancel", onUp);
    });

    // Double-click the handle to reset a tile back into the grid flow.
    handle.addEventListener("dblclick", (event) => {
      event.preventDefault();
      delete sizes[id];
      saveSizes();
      clearEntry(tile);
      updateGridHeight();
    });
  });

  updateGridHeight();
  reclampPinned();
})();