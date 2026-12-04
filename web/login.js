"use strict";
(function () {
  var form = document.getElementById("pinform");
  var pin = document.getElementById("pin");
  var msg = document.getElementById("pinmsg");
  pin.focus();
  form.addEventListener("submit", function (ev) {
    ev.preventDefault();
    msg.textContent = "";
    fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-WNA": "1" },
      body: JSON.stringify({ pin: pin.value.trim() }),
      credentials: "same-origin"
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (data) {
        if (r.ok) { location.replace("/"); return; }
        msg.textContent = data.error || "That did not work. Try again.";
        pin.value = "";
        pin.focus();
      });
    }).catch(function () {
      msg.textContent = "Could not reach the PC. Is Tailscale on, and is the app open on the PC?";
    });
  });
})();
