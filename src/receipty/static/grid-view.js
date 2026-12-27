// Receipts grid view: drag the corner handle to resize a tile; sizes persist
// per receipt in localStorage. Double-click the handle to reset a tile.
(() => {
  "use strict";
  const STORE_KEY = "recei…izes";
  const MIN = 112;
  const MAX = 640;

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
      /* storage unavailable (private mode etc.) — resizing still works per session */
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

  const applySize = (tile, width, height) => {
    tile.style.width = width + "px";
    tile.style.setProperty("--tile-h", height + "px");
    const unit = trackUnit();
    if (unit > 0) {
      tile.style.gridColumn = "span " + Math.max(1, Math.ceil(width / unit));
    }
  };

  const clearSize = (tile) => {
    tile.style.width = "";
    tile.style.height = "";
    tile.style.gridColumn = "";
    tile.style.removeProperty("--tile-h");
  };

  document.querySelectorAll(".grid-tile").forEach((tile) => {
    const id = tile.dataset.receipt;
    if (!id) return;
    const stored = sizes[id];
    if (stored && stored.w > 0 && stored.h > 0) {
      applySize(tile, stored.w, stored.h);
    }

    const handle = tile.querySelector(".grid-resize");
    if (!handle) return;

    handle.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      tile.classList.add("resizing");
      const rect = tile.getBoundingClientRect();
      const startX = event.clientX;
      const startY = event.clientY;
      const startWidth = rect.width;
      const startHeight = rect.height;

      const onMove = (move) => {
        const width = Math.min(MAX, Math.max(MIN, startWidth + move.clientX - startX));
        const height = Math.min(MAX, Math.max(MIN, startHeight + move.clientY - startY));
        applySize(tile, width, height);
      };
      const onUp = () => {
        tile.classList.remove("resizing");
        handle.removeEventListener("pointermove", onMove);
        handle.removeEventListener("pointerup", onUp);
        handle.removeEventListener("pointercancel", onUp);
        const final = tile.getBoundingClientRect();
        sizes[id] = { w: Math.round(final.width), h: Math.round(final.height) };
        saveSizes();
      };
      handle.addEventListener("pointermove", onMove);
      handle.addEventListener("pointerup", onUp);
      handle.addEventListener("pointercancel", onUp);
    });

    handle.addEventListener("dblclick", (event) => {
      event.preventDefault();
      delete sizes[id];
      saveSizes();
      clearSize(tile);
    });
  });
})();