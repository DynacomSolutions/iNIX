// Background script of the fixture extension.
browser.runtime.onInstalled.addListener(() => {
  console.log("iNIX Safari fixture installed");
});

browser.runtime.onMessage.addListener((message) => {
  if (message && message.type === "ping") {
    return Promise.resolve({ type: "pong" });
  }
  return undefined;
});
