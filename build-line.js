/* The build line: which commit the served files came from, when the record was written, and how
   many files it hashes. Read from /build.json at load, so the line names the build actually
   served rather than the one the HTML was written for. */
(function () {
  "use strict";
  var el = document.getElementById("build-line");
  if (!el || typeof fetch !== "function") { return; }
  fetch("./build.json", { cache: "no-store" }).then(function (response) {
    return response.json();
  }).then(function (record) {
    var sha = record && record.commit ? String(record.commit).slice(0, 7) : "";
    var files = record && record.files ? Object.keys(record.files).length : 0;
    var when = record && record.generated ? String(record.generated).replace("T", " ").replace("Z", " UTC") : "";
    el.textContent = "build " + sha + " generated " + when + ", " + files + " files hashed";
  }).catch(function () {
    el.textContent = "build record unavailable";
  });
})();
