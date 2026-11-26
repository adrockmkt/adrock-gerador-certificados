"use strict";
document.getElementById("select-available")?.addEventListener("click", () => {
  document.querySelectorAll('input[name="certificate_ids"]:not(:disabled)').forEach(input => { input.checked = true; });
});
document.getElementById("clear-selection")?.addEventListener("click", () => {
  document.querySelectorAll('input[name="certificate_ids"]').forEach(input => { input.checked = false; });
});
