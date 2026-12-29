// Render the real frontend in headless Chrome with mocked API responses.
const fs = require("fs");
const path = require("path");
const http = require("http");
const { spawn } = require("child_process");

const [chrome, fixturePath, profile] = process.argv.slice(2);
const fixture = JSON.parse(fs.readFileSync(fixturePath, "utf8"));
const staticDir = path.join(__dirname, "..", "static");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://localhost");
  const json = (data) => {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify(data));
  };
  if (url.pathname === "/api/status") return json(fixture.status);
  if (url.pathname === "/api/videos") return json(fixture.videos);
  if (url.pathname === "/api/search") return json(fixture.matches);
  if (url.pathname === "/api/moments") return json(fixture.moments || []);
  const file = url.pathname === "/" ? "index.html" :
    url.pathname.startsWith("/static/") ? path.basename(url.pathname) : null;
  if (file && fs.existsSync(path.join(staticDir, file))) {
    const types = { ".html": "text/html", ".js": "application/javascript", ".css": "text/css" };
    res.writeHead(200, { "Content-Type": types[path.extname(file)] || "application/octet-stream" });
    return fs.createReadStream(path.join(staticDir, file)).pipe(res);
  }
  res.writeHead(404);
  res.end();
});

let browser;
let ws;
async function main() {
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const port = server.address().port;
  browser = spawn(chrome, [
    "--headless=new", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage",
    "--no-first-run", "--remote-debugging-port=0", "--user-data-dir=" + profile, "about:blank",
  ], { stdio: "ignore" });

  let debugPort;
  for (let i = 0; i < 100; i++) {
    const p = path.join(profile, "DevToolsActivePort");
    if (fs.existsSync(p)) {
      debugPort = fs.readFileSync(p, "utf8").split("\n")[0];
      if (debugPort) break;
    }
    await sleep(100);
  }
  if (!debugPort) throw new Error("Chrome did not start");
  const targets = await (await fetch("http://127.0.0.1:" + debugPort + "/json")).json();
  const page = targets.find((t) => t.type === "page");
  ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });

  let id = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error)));
      else resolve(msg.result);
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const n = ++id;
    pending.set(n, { resolve, reject });
    ws.send(JSON.stringify({ id: n, method, params }));
  });
  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };

  await send("Page.enable");
  await send("Page.navigate", { url: "http://127.0.0.1:" + port + "/" });
  let ready = false;
  for (let i = 0; i < 100; i++) {
    ready = await evaluate('document.querySelectorAll("#videoList li").length > 0');
    if (ready) break;
    await sleep(100);
  }
  if (!ready) throw new Error("Frontend did not load");
  await evaluate('(() => { const input = document.getElementById("searchInput"); input.value = "American Sign Language"; input.dispatchEvent(new Event("input", { bubbles: true })); })()');
  for (let i = 0; i < 100; i++) {
    if (await evaluate('document.querySelectorAll(".match-card").length > 0')) break;
    await sleep(100);
  }
  const out = await evaluate('({' +
    'license: document.getElementById("licenseBar").textContent,' +
    'titles: Array.from(document.querySelectorAll(".match-card .muted")).map(e => e.textContent),' +
    'injected: document.querySelectorAll("#licenseBar img, #licenseBar svg, .match-card img, .match-card b").length,' +
    'unsafeLinks: Array.from(document.querySelectorAll("#licenseBar a")).filter(a => !/^https?:/.test(a.href)).length,' +
    'xss: Boolean(window.__xss)' +
    '})');
  console.log(JSON.stringify(out));
}

function cleanup() {
  try { if (ws) ws.close(); } catch (_) {}
  try { if (browser) browser.kill("SIGKILL"); } catch (_) {}
  server.close();
}
const timer = setTimeout(() => { console.error("Browser test timed out"); cleanup(); process.exit(1); }, 45000);
main().then(
  () => { clearTimeout(timer); cleanup(); process.exit(0); },
  (err) => { clearTimeout(timer); console.error(err); cleanup(); process.exit(1); }
);
