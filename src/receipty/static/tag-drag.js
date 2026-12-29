// Drag a tag from the tag bar onto a receipt card or grid tile to add it.
// The tag travels as an "application/x-receipty-tag" dataTransfer item; the
// drop POSTs /api/v1/receipts/{id}/tags and updates the page in place (chip
// on the card, count on the tag bar chip).
(() => {
  "use strict";
  const TAG_TYPE = "application/x-receipty-tag";

  let activeDrag = false;
  let hovered = null;

  const setHover = (target) => {
    if (hovered === target) return;
    if (hovered) hovered.classList.remove("tag-drop-hover");
    hovered = target;
    if (hovered) hovered.classList.add("tag-drop-hover");
  };

  const receiptTarget = (node) =>
    node && node.closest ? node.closest(".card[data-receipt], .grid-tile[data-receipt]") : null;

  // Drag sources: the tag bar chips (the "all" chip has no data-tag). The
  // listeners are delegated so chips created later by tag-create.js are
  // draggable without rebinding.
  let dragChip = null;

  document.addEventListener("dragstart", (event) => {
    const chip = event.target.closest ? event.target.closest(".tag-bar a[data-tag]") : null;
    if (!chip) return;
    dragChip = chip;
    activeDrag = true;
    chip.classList.add("dragging");
    event.dataTransfer.setData(TAG_TYPE, chip.dataset.tag);
    event.dataTransfer.setData("text/plain", chip.dataset.tag);
    event.dataTransfer.effectAllowed = "copy";
  });

  document.addEventListener("dragend", () => {
    activeDrag = false;
    if (dragChip) dragChip.classList.remove("dragging");
    dragChip = null;
    setHover(null);
  });

  document.addEventListener("dragover", (event) => {
    if (!activeDrag) return;
    const target = receiptTarget(event.target);
    if (!target) {
      setHover(null);
      return;
    }
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    setHover(target);
  });

  document.addEventListener("dragleave", (event) => {
    if (hovered && (!event.relatedTarget || !hovered.contains(event.relatedTarget))) {
      setHover(null);
    }
  });

  const flash = (target, className) => {
    target.classList.add(className);
    setTimeout(() => target.classList.remove(className), 700);
  };

  // Insert a chip into a card where the server would have placed it: on the
  // existing .card-line (description row), else wrapped around the first
  // attachment line, else a right-aligned row of its own.
  const chipHolder = (card) => {
    let holder = card.querySelector(".card-tags");
    if (holder) return holder;
    holder = document.createElement("small");
    holder.className = "card-tags";
    const line = card.querySelector(".card-line");
    if (line) {
      line.appendChild(holder);
      return holder;
    }
    const row = document.createElement("div");
    row.className = "card-line";
    const firstAttachment = card.querySelector(".card > small");
    if (firstAttachment) {
      firstAttachment.replaceWith(row);
      row.append(firstAttachment, holder);
    } else {
      row.appendChild(holder);
      card.appendChild(row);
    }
    return holder;
  };

  const addChip = (card, tag) => {
    const holder = chipHolder(card);
    const existing = [...holder.querySelectorAll(".tag-chip")].some((chip) => chip.textContent === tag);
    if (existing) return;
    const chip = document.createElement("span");
    chip.className = "tag-chip";
    chip.textContent = tag;
    holder.appendChild(chip);
  };

  const bumpTagCount = (tag) => {
    const chip = document.querySelector('.tag-bar a[data-tag="' + CSS.escape(tag) + '"]');
    if (!chip) return;
    const match = chip.textContent.match(/^(.*\()(\d+)\)$/);
    if (!match) return;
    chip.textContent = match[1] + (parseInt(match[2], 10) + 1) + ")";
  };

  document.addEventListener("drop", (event) => {
    if (!activeDrag) return;
    // Suppress the native link-drag side effects (text insertion, navigation)
    // wherever the drop lands outside the receipt targets.
    event.preventDefault();
    const tag = event.dataTransfer.getData(TAG_TYPE);
    const target = receiptTarget(event.target);
    setHover(null);
    if (!tag || !target) return;
    const receiptId = target.dataset.receipt;
    const current = (target.dataset.tags || "").split(",").filter(Boolean);
    if (current.includes(tag)) return; // already tagged — nothing to write
    fetch("/api/v1/receipts/" + encodeURIComponent(receiptId) + "/tags", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tag: tag }),
    })
      .then((response) => {
        if (!response.ok) throw new Error("HTTP " + response.status);
        return response.json();
      })
      .then((receipt) => {
        const tags = (receipt.fields && receipt.fields.tags) || [];
        target.dataset.tags = tags.join(",");
        if (target.classList.contains("card")) addChip(target, tag);
        bumpTagCount(tag);
        flash(target, "tag-drop-ok");
      })
      .catch((error) => {
        console.warn("Could not add tag:", error);
        flash(target, "tag-drop-error");
      });
  });
})();