(function () {
  var form = document.getElementById("filters");
  var rows = Array.prototype.slice.call(document.querySelectorAll("#groups tbody tr"));
  var count = document.getElementById("count");
  var empty = document.getElementById("empty");

  function apply() {
    var view = form.elements.view.value;
    var project = form.elements.project.value;
    var shared = form.elements.shared.checked;
    var shown = 0;
    rows.forEach(function (row) {
      var visible =
        (!view || row.dataset.view === view) &&
        (!project || row.dataset.project === project) &&
        (!shared || Number(row.dataset.families) > 1);
      row.hidden = !visible;
      if (visible) shown += 1;
    });
    count.textContent = shown + " of " + rows.length + " changes";
    empty.hidden = shown !== 0;
  }

  form.addEventListener("change", apply);
  form.addEventListener("submit", function (event) { event.preventDefault(); });
  apply();
})();
