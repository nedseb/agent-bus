// Opens the web page in a headless Chrome for make_demo.py: one JSON command per line on the input, one answer per line.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";

const [chrome, width, height, scale] = process.argv.slice(2);
const profile = mkdtempSync(join(tmpdir(), "agent-bus-demo-"));
const browser = spawn(chrome, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run", "--hide-scrollbars", "about:blank"]);

const port = await new Promise((resolve, reject) => {
  browser.on("error", reject);
  browser.stderr.on("data", (text) => {
    const found = /ws:\/\/127\.0\.0\.1:(\d+)/.exec(text);
    if (found) resolve(found[1]);
  });
});
const pages = await (await fetch(`http://127.0.0.1:${port}/json`)).json();
const socket = new WebSocket(pages.find((page) => page.type === "page").webSocketDebuggerUrl);
await new Promise((resolve) => (socket.onopen = resolve));
const waiting = new Map();
socket.onmessage = ({ data }) => {
  const { id, result, error } = JSON.parse(data);
  waiting.get(id)?.(result ?? { error });
  waiting.delete(id);
};
let last = 0;
const send = (method, params = {}) =>
  new Promise((resolve) => {
    waiting.set(++last, resolve);
    socket.send(JSON.stringify({ id: last, method, params }));
  });

const actions = {
  open: ({ url }) => send("Page.navigate", { url }),
  type: ({ text }) => send("Input.insertText", { text }),
  snap: async () => (await send("Page.captureScreenshot", { format: "png" })).data,
  js: async ({ code }) => {
    const { result, exceptionDetails } = await send("Runtime.evaluate", { expression: code, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  },
};

await send("Emulation.setDeviceMetricsOverride", { width: Number(width), height: Number(height), deviceScaleFactor: Number(scale), mobile: false });
await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }] });
await send("Network.setUserAgentOverride", { userAgent: "Chrome", acceptLanguage: "en-US,en" });
await send("Emulation.setLocaleOverride", { locale: "en-GB" });

for await (const line of createInterface({ input: process.stdin })) {
  const { action, ...options } = JSON.parse(line);
  let answer;
  try {
    answer = { value: (await actions[action](options)) ?? null };
  } catch (error) {
    answer = { error: error.message };
  }
  process.stdout.write(`${JSON.stringify(answer)}\n`);
}
const closed = new Promise((resolve) => browser.on("exit", resolve));
browser.kill();
await closed;
rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
process.exit();
