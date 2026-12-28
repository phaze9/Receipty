// Text field at the end of the tag bar: typing a name and pressing Enter
// creates a new tag chip (count 0). Tags only exist on receipts, so the chip
// persists once it is dragged onto a receipt — tag-drag.js then writes the
// tag via POST /api/v1/receipts/{id}/tags and the chip counts up.
(() => {
  "use strict";
  const form = document.querySelector(".tag-bar .tag-create");
  if (!form) return;
  const input = form.elements.tag;

  const barTags = () =>
    [...document.querySelectorAll(".tag-bar a[data-tag]")].map((chip) => chip.dataset.tag);

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const tag = input.value.trim().toLowerCase(); // same normalization as the server
    input.value = "";
    if (!tag || barTags().includes(tag)) {
      input.focus();
      return;
    }
    const chip = document.createElement("a");
    chip.className = "tag-new";
    chip.draggable = true;
    chip.dataset.tag = tag;
    chip.textContent = tag + " (0)";
    form.before(chip);
    input.focus();
  });
})();