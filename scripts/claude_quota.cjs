// Local desktop only. Use the built-in /usage command, never a model prompt.
// The terminal and authentication stay inside Claude Code. Emit only a number
// or one of a fixed set of statuses. Do not submit on an unfamiliar screen.
"use strict";
const { stripVTControlCharacters } = require("node:util");
const { isAbsolute } = require("node:path");

function parse(text) {
  const compact = stripVTControlCharacters(text).replace(/\s/g, "").toLowerCase();
  if (/lastknown|couldnotload|failedto|unableto|errorloading|ratelimited|tryagainlater/.test(compact)) return { state: "unavailable" };
  if (/trustthisfolder|signintocontinue|\/login|loginrequired|acceptterms/.test(compact)) return { state: "access" };
  const match = compact.match(/currentweek\(allmodels\)[^%0-9]{0,160}(\d{1,3})%used/);
  if (match && Number(match[1]) <= 100) return { state: "ok", week: Number(match[1]) };
  return null;
}

function run() {
  let terminal, stage = "opening", raw = "", started = Date.now();
  const [modulePath, cli] = process.argv.slice(2);
  function finish(data) {
    if (stage === "done") return;
    stage = "done";
    try { if (terminal) terminal.kill(); } catch {}
    process.stdout.write(JSON.stringify(data) + "\n", () => setTimeout(() => process.exit(0), 120));
  }
  const fail = () => finish({ state: "unavailable" });
  process.once("uncaughtException", fail);
  process.once("unhandledRejection", fail);
  if (!isAbsolute(cli) || !isAbsolute(modulePath)) return fail();
  const pty = require(modulePath);
  terminal = pty.spawn(cli, ["--strict-mcp-config", "--no-chrome", "--tools", "", "--setting-sources", ""], {
    cols: 132, rows: 48, name: "xterm-256color", cwd: process.cwd(),
    env: { ...process.env, DISABLE_AUTOUPDATER: "1", DISABLE_TELEMETRY: "1", TERM: "xterm-256color" }
  });
  terminal.onData(chunk => { raw = (raw + chunk).slice(-96000); });
  terminal.onExit(fail);
  const timeout = setTimeout(fail, 18000);
  const timer = setInterval(() => {
    if (stage === "done") { clearInterval(timer); clearTimeout(timeout); return; }
    const screen = stripVTControlCharacters(raw).replace(/\s/g, "").toLowerCase();
    const status = parse(raw);
    if (status && status.state !== "ok") return finish(status);
    const ms = Date.now() - started;
    if (stage === "opening" && ms > 1400 && screen.includes("❯") && screen.includes("claudecode")) {
      stage = "menu";
      raw = "";
      started = Date.now();
      terminal.write("/usage");
    } else if (stage === "menu" && ms > 900 && screen.includes("/usage") &&
               /planusage|usageandlimit|usagecost|showusage|usageandactivity/.test(screen)) {
      stage = "reading";
      raw = "";
      started = Date.now();
      terminal.write("\r");
    } else if (stage === "reading" && ms > 2700 && status) {
      finish(status);
    }
  }, 180);
}

module.exports = { parse };
if (require.main === module) run();
