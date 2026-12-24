// Keyboard shortcuts for labeling: P = pass, F = fail. Ignored while typing in a field.
document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  const target = event.target;
  if (target instanceof HTMLElement && target.closest("input, textarea, select")) return;
  const form = document.getElementById("verdicts");
  if (!form) return;
  const verdict = { p: "pass", f: "fail" }[event.key.toLowerCase()];
  if (!verdict) return;
  const button = form.querySelector(`button[value="${verdict}"]`);
  if (button) {
    event.preventDefault();
    form.requestSubmit(button);
  }
});
