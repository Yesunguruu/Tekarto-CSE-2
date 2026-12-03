#!/usr/bin/env node
'use strict';
/* Halo Spectrum launcher: serves the page and prints live logs from it. No dependencies.
   Usage: node server.js [port] [--no-open]      Keys: o = open browser, q / Ctrl+C = quit */
const http = require('http'), fs = require('fs'), path = require('path'), { exec } = require('child_process');

const PAGE = path.join(__dirname, 'halo-spectrum.html');
const args = process.argv.slice(2);
const START_PORT = Number(process.env.PORT || args.find((a) => /^\d+$/.test(a))) || 8080;
const HOST = '127.0.0.1', T0 = Date.now();
let port = START_PORT, lastTick = 0, connected = false, ticks = 0, events = 0, spin = 0;

const K = { r: '\x1b[0m', d: '\x1b[2m', b: '\x1b[1m', red: '\x1b[31m', grn: '\x1b[32m', ylw: '\x1b[33m', mag: '\x1b[35m', cyn: '\x1b[36m' };
const LV = { INFO: K.cyn, STAT: K.grn, HTTP: K.mag, WARN: K.ylw, ERROR: K.red, WAIT: K.d };
const p2 = (n, l = 2) => String(n).padStart(l, '0');
const clock = () => { const d = new Date(); return p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds()) + '.' + p2(d.getMilliseconds(), 3); };
const log = (lv, msg) => console.log(K.d + clock() + K.r + ' ' + LV[lv] + lv.padEnd(5) + K.r + ' ' + msg);
const clean = (s) => String(s).replace(/[\x00-\x1f\x7f-\x9f]/g, ' ').slice(0, 200); // never let the page inject terminal escapes
const meter = (v, w = 10) => { const n = Math.round(Math.max(0, Math.min(1, +v || 0)) * w); return K.cyn + '█'.repeat(n) + K.d + '░'.repeat(w - n) + K.r; };
const url = () => 'http://' + HOST + ':' + port;

function onTelemetry(raw) {
  let m;
  try { m = JSON.parse(raw); } catch (e) { return log('WARN', 'ignored a malformed telemetry packet'); }
  if (m.t === 'event') {
    events++;
    log(m.level === 'error' ? 'ERROR' : m.level === 'warn' ? 'WARN' : 'INFO', K.b + '[page]' + K.r + ' ' + clean(m.msg));
  } else if (m.t === 'tick') {
    if (!connected) { connected = true; log('INFO', 'browser connected (' + (+m.w | 0) + '×' + (+m.h | 0) + ' canvas)'); }
    lastTick = Date.now(); ticks++;
    log('STAT', 'fps ' + String(+m.fps | 0).padStart(3) + '  ' + clean(m.mode).padEnd(5) + (m.paused ? ' ❚❚' : ' ▶ ') +
      ' bass ' + meter(m.bass) + ' mid ' + meter(m.mid) + ' high ' + meter(m.high) + '  beats ' + (+m.beats | 0));
  }
}

const server = http.createServer((req, res) => {
  const t = Date.now(), p = req.url.split('?')[0];
  if (req.method === 'POST' && p === '/log') {
    let body = '';
    req.on('data', (c) => { body += c; if (body.length > 4096) req.destroy(); });
    req.on('end', () => { res.writeHead(204).end(); onTelemetry(body); });
    return;
  }
  if (p === '/favicon.ico') return res.writeHead(204).end();
  if (req.method === 'GET' && (p === '/' || p === '/halo-spectrum.html')) {
    return fs.readFile(PAGE, (err, buf) => {
      res.writeHead(err ? 500 : 200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' })
        .end(err ? 'halo-spectrum.html must sit next to server.js' : buf);
      log(err ? 'ERROR' : 'HTTP', req.method + ' ' + p + ' → ' + (err ? 500 : 200) + ' (' + (Date.now() - t) + 'ms)');
    });
  }
  res.writeHead(404).end('Not found');
  log('HTTP', req.method + ' ' + p + ' → 404');
});

server.on('error', (e) => {
  if (e.code === 'EADDRINUSE' && port < START_PORT + 10) { log('WARN', 'port ' + port + ' is busy, trying ' + (port + 1)); port++; server.listen(port, HOST); }
  else { log('ERROR', e.message); process.exit(1); }
});

function openBrowser() {
  const cmd = process.platform === 'darwin' ? 'open' : process.platform === 'win32' ? 'start ""' : 'xdg-open';
  exec(cmd + ' ' + url(), (e) => { if (e) log('WARN', 'could not open a browser automatically, visit ' + url() + ' yourself'); });
}

server.on('listening', () => {
  console.log('\n' + K.b + K.cyn + '  HALO SPECTRUM' + K.r + K.d + '  3D procedural audio visualizer' + K.r);
  console.log('  ' + K.b + url() + K.r + K.d + '   o = open browser · q / Ctrl+C = quit' + K.r + '\n');
  log('INFO', 'server listening on ' + url());
  if (!args.includes('--no-open')) openBrowser();
});

/* constant heartbeat: if no browser is sending data, keep the terminal alive with a waiting line */
setInterval(() => {
  if (Date.now() - lastTick < 2500) return;
  if (connected) { connected = false; log('WARN', 'browser went quiet (tab hidden or closed?)'); }
  log('WAIT', '⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏'[spin++ % 10] + ' waiting for a browser at ' + url() + '  · up ' + Math.round((Date.now() - T0) / 1000) + 's');
}, 1000);

function quit() {
  log('INFO', 'shutting down · up ' + Math.round((Date.now() - T0) / 1000) + 's · ' + ticks + ' telemetry ticks · ' + events + ' page events');
  server.close(); process.exit(0);
}
process.on('SIGINT', quit); process.on('SIGTERM', quit);
if (process.stdin.isTTY) {
  process.stdin.setRawMode(true); process.stdin.resume();
  process.stdin.on('data', (k) => { k = String(k); if (k === 'q' || k === '\x03') quit(); else if (k === 'o') openBrowser(); });
}

server.listen(port, HOST);
