// Shared by the setup and settings pages. Everything shown is put in with textContent, never as HTML.
"use strict";

function el(tag, props, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (key === "class") node.className = value;
    else if (key.startsWith("aria-") || key === "for" || key === "list") node.setAttribute(key, value);
    else node[key] = value;
  }
  node.append(...children);
  return node;
}

// Sends JSON with the page's token. Resolves to {ok, status, body}; only a lost connection throws.
async function send(method, url, body) {
  const token = document.querySelector('meta[name="netmonlt-token"]').content;
  let response;
  try {
    response = await fetch(url, {
      method, cache: "no-store",
      headers: { "Content-Type": "application/json", "X-NetMonLT-Token": token },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("NetMonLT is not answering. Check that it is still running, then try again.");
  }
  let data = {};
  try { data = await response.json(); } catch { /* an empty or non-JSON answer */ }
  if (typeof data.detail !== "string") {
    data.detail = response.status === 403
      ? "This page is out of date. Reload it and try again."
      : "Something went wrong (code " + response.status + "). Reload the page and try again.";
  } else if (data.detail === "missing or invalid change token") {
    data.detail = "This page is out of date because NetMonLT was restarted. Reload it and try again.";
  }
  return { ok: response.ok, status: response.status, body: data };
}
