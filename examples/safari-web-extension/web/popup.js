// Popup script of the fixture extension.
browser.runtime.sendMessage({ type: "ping" }).then((reply) => {
  document.getElementById("status").textContent = reply && reply.type === "pong" ? "Ready." : "No reply.";
});
