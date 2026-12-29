// Tag editor on the receipt detail page: the overview tag bar becomes an
// editor — chips toggle this receipt's tags (active = carried by the
// receipt) and the field at the end creates tags that exist nowhere yet.
// A hidden input carries the comma-separated selection to the server,
// which normalizes tags on write.
(() => {
  "use strict";
  const bar = document.querySelector(".tag-editor-bar");
  if (!bar) return;
  const form = bar.closest("form");
  const hidden = form && form.querySelector('input[name="tags"]');
  const input = bar.querySelector(".tag-editor-new");
  if (!hidden || !input) return;

  const chips = () => [...bar.querySelectorAll("button[data-tag]")];
  const sync = () => {
    hidden.value = chips()
      .filter((chip) => chip.classList.contains("active"))
      .map((chip) => chip.dataset.tag)
      .join(", ");
  };

  bar.addEventListener("click", (event) => {
    const chip = event.target.closest("button[data-tag]");
    if (!chip) return;
    chip.classList.toggle("active");
    sync();
  });

  // The field sits inside the editor form: Enter adds the tag instead of
  // submitting, trimmed and lowercased like the server normalization.
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const tag = input.value.trim().toLowerCase();
    input.value = "";
    if (!tag) {
      input.focus();
      return;
    }
    let chip = chips().find((candidate) => candidate.dataset.tag === tag);
    if (!chip) {
      chip = document.createElement("button");
      chip.type = "button";
      chip.className = "tag-toggle";
      chip.dataset.tag = tag;
      chip.textContent = tag + " (0)";
      bar.insertBefore(chip, input);
    }
    chip.classList.add("active");
    sync();
    input.focus();
  });
})();