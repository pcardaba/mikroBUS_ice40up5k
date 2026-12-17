/* mkbus_ice40up5k cockpit: Blocks page (hard blocks of the FPGA) and Memory page (RAM / ROM generator). */
"use strict";

S.blk = { data: null, sel: "pll", params: {}, out: null, error: "", list: [] };
S.mem = { params: { name: "ram0", kind: "sp", depth: 1024, width: 16, impl: "auto", write_mode: "read_first" },
          out: null, est: null, estimating: false, error: "", list: [] };

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); }
  catch (e) {                                            // fallback for browsers without the clipboard API
    const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
    document.execCommand("copy"); ta.remove();
  }
  toast("Copied to the clipboard");
}

async function addFiles(files) {
  try {
    let r = await api("/api/project/addfiles", { files });
    if (r.exists) {
      if (!confirm("These files already exist and will be replaced:\n" + r.exists.join("\n"))) return;
      r = await api("/api/project/addfiles", { files, overwrite: true });
    }
    toast("Added: " + r.written.join(", ") + (r.added_to_sources.length ? " (and to the sources list)" : ""));
    S.project = r.project;
    await refresh();
  } catch (e) { toast(e.message, "e"); }
}

function codeBox(title, text, id) {
  return `<h3>${esc(title)}</h3><pre class="box code" id="${id}">${esc(text)}</pre>`;
}

// ------------------------------------------------------------------------------------------
// Blocks page

function viewBlocks() {
  if (!S.project) return needProject();
  const b = S.blk;
  if (!b.data) return '<div class="card"><p class="muted">Reading the blocks of the FPGA…</p></div>';
  const groups = {};
  for (const x of b.data.blocks) (groups[x.group] = groups[x.group] || []).push(x);
  const list = Object.entries(groups).map(([g, xs]) => `<h3>${esc(g)}</h3>` + xs.map((x) =>
    `<div class="blk${b.sel === x.id ? " on" : ""}" data-blk="${esc(x.id)}"><div class="row"><b>${esc(x.title)}</b><span class="spacer"></span>
      <span class="pill${x.used ? " ok" : ""}" title="used by the last build / ${esc(x.available_what || "available on the chip")}">${x.used} / ${x.available}${x.available_what ? " pins" : ""}</span></div>
      <div class="small muted">${esc(x.short)}</div></div>`).join("")).join("");
  const x = b.data.blocks.find((y) => y.id === b.sel) || b.data.blocks[0];
  const io = x.doc && x.doc.board_summary;
  let detail = `<h2>${esc(x.title)}</h2><p>${esc(x.text)}</p>${x.warn ? `<div class="msg w">${esc(x.warn)}</div>` : ""}
    ${io ? `<div class="msg w">${esc(io)} <a href="#" data-goto="pins" data-hl="${esc(x.doc.feature || "")}">See them on the Pins page</a>.</div>` : ""}
    <p class="small muted">${io ? "Pins of this board that can take it" : "On the chip"}: ${x.available}. Used by the last build: ${b.data.built ? x.used : "build first to know"}${io && b.data.built ? " (all I/O cells of the design)" : ""}.</p>
    ${rulesHtml(x.doc)}${docLinks(x.doc)}<div id="blk_doc">${docHtml(x)}</div>`;
  if (x.kind === "link") {
    detail += `<button class="primary" data-goto="memory">Open the Memory page</button>`;
  } else {
    if (x.kind === "generator") detail += blockForm(x);
    detail += `<div id="blk_out">${blkOutHtml()}</div>`;
  }
  const mine = b.list.filter((m) => ["pll", "osc", "lfosc", "rgb", "warmboot"].includes(m.kind));
  const gen = mine.length ? `<div class="card"><h2>In this project</h2>${mine.map((m) =>
    `<div class="row small"><span class="mono">${esc(m.file)}</span><span class="pill">${esc(m.kind)}</span><span class="spacer"></span>
     <button class="small" data-editblk='${esc(JSON.stringify(m))}'>Edit</button></div>`).join("")}</div>` : "";
  return `<div class="grid2" style="grid-template-columns:minmax(300px,380px) 1fr"><div class="card">
      <p class="small muted" style="margin-top:0">Hard blocks of the iCE40UP5K, all supported by the open-source tools (count: used by the last build / on the chip; for the I/O blocks: / pins of this board that can take it).
      Block RAM and the multipliers (DSP) are used by themselves from plain Verilog; UART and most SPI / I2C are made in logic.</p>${list}</div>
    <div><div class="card">${detail}</div>${gen}</div></div>`;
}

// documentation of a block: links to Lattice's documents (always visible) and an expandable practical summary
function docLinks(d) {
  if (!d || !d.links || !d.links.length) return "";
  return `<div class="doclinks"><span class="small muted">Documentation (Lattice: data sheet, technical notes on the iCE40 UltraPlus page):</span>
    ${d.links.map(([label, url]) => `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>`).join("")}</div>`;
}

// primitive port -> what it is connected to in the generated wrapper (from the module text)
function wrapperConnections() {
  const m = S.blk.out && S.blk.out.module && S.blk.out.module.match(/`ifdef SYNTHESIS[\s\S]*?\)\s*u_\w+\s*\(([\s\S]*?)\);/);
  const out = {};
  if (m) for (const [, port, sig] of m[1].matchAll(/\.(\w+)\(([^()]*)\)/g)) out[port] = sig.trim();
  return out;
}

const TIMING_LABEL = { clock: "clock", sync: "sync to …", async: "asynchronous OK", strobe: "clean pulse", quasi: "setting", pad: "pin" };
const TIMING_HELP = {
  clock: "A clock input or output: connect a clock (pin CLK, PLL, oscillator ...).",
  sync: "Synchronous: sampled on an edge of the named clock. Drive it from flip-flops clocked by that clock.",
  async: "Asynchronous: may change at any time, from any clock domain or a pin (outputs: synchronize before use).",
  strobe: "Edge-sensitive control: every edge acts, so it must be a clean pulse from a flip-flop (a glitch counts). No clock relation.",
  quasi: "A setting: change it rarely, then restart the block (reset) or accept a short disturbance.",
  pad: "Connected to the pin, through the I/O buffer (no logic in between).",
};

// always visible: the wiring rules that avoid the usual mistakes
function rulesHtml(d) {
  if (!d || !d.rules || !d.rules.length) return "";
  return `<div class="rules"><b>Wiring rules</b><ul>${d.rules.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
    <div class="small muted">Per-pin timing: "About this block" below.</div></div>`;
}

function docHtml(x) {
  const d = x.doc;
  if (!d || !d.what) return "";
  const conn = x.kind === "generator" ? wrapperConnections() : null;
  const portOf = (name) => name.split(/[,\s]/)[0].replace(/\[.*$/, "");
  const shown = (sig) => sig === undefined ? "" : sig === "" ? '<span class="muted">not used</span>'
    : /^\d+'[bdh]|^1'b|^~?\d/.test(sig) ? `<span class="muted mono">${esc(sig)}</span>` : `<b class="mono">${esc(sig)}</b>`;
  const tm = d.timing || {};
  const tpill = (n) => { const x = tm[n]; if (!x) return ""; const [kind, clk] = x;
    return `<span class="tpill ${kind}" title="${esc(TIMING_HELP[kind] || "")}">${esc(kind === "sync" ? "sync to " + clk : TIMING_LABEL[kind] || kind)}</span>`; };
  const pins = d.pins && d.pins.length ? `<h4>Pins</h4><p class="small muted" style="margin:0 0 4px">Timing: how each input may be driven
      relative to the clocks. ${Object.entries(TIMING_LABEL).map(([k, l]) => `<span class="tpill ${k}" title="${esc(TIMING_HELP[k])}">${esc(l)}</span>`).join(" ")}
      (hover for the meaning).</p>
    <table class="small doctable"><tr><th>Pin</th><th></th>${conn ? "<th>In your wrapper</th>" : ""}<th>Timing</th><th>What it does</th></tr>
    ${d.pins.map(([n, dir, txt]) => `<tr><td class="mono">${esc(n)}</td><td><span class="pill ${dir}">${dir}</span></td>
      ${conn ? `<td>${shown(conn[portOf(n)])}</td>` : ""}<td>${tpill(n)}</td><td>${esc(txt)}${tm[n] && tm[n][2] ? `<div class="tnote">${esc(tm[n][2])}</div>` : ""}</td></tr>`).join("")}</table>` : "";
  const sets = d.settings && d.settings.length ? `<h4>Settings (parameters)</h4><table class="small doctable"><tr><th>Parameter</th><th>Values</th><th>What it does</th></tr>
    ${d.settings.map(([n, v, txt]) => `<tr><td class="mono">${esc(n)}</td><td class="mono">${esc(v)}</td><td>${esc(txt)}</td></tr>`).join("")}</table>` : "";
  const board = d.board_pins ? `<h4>Pins of this board that can take it</h4><p class="small">${d.board_pins.map(esc).join(", ")}</p>
    <p class="small muted">Not possible on: ${d.board_pins_not.map(esc).join(", ")}.</p>` : "";
  return `<details class="doc" id="blk_doc_d"${S.blk.docOpen ? " open" : ""}><summary>About this block: how it works, pins, settings</summary>
    ${d.what.map((p) => `<p>${esc(p)}</p>`).join("")}
    ${d.uses && d.uses.length ? `<h4>Typical uses</h4><ul>${d.uses.map((u) => `<li>${esc(u)}</li>`).join("")}</ul>` : ""}
    ${pins}${sets}${board}
    ${d.notes && d.notes.length ? `<h4>Good to know</h4><ul>${d.notes.map((u) => `<li>${esc(u)}</li>`).join("")}</ul>` : ""}
  </details>`;
}

function blkOutHtml() {
  const b = S.blk;
  if (b.error) return `<div class="msg e">${esc(b.error)}</div>`;
  if (!b.out) return "";
  const prim = b.out.primitive ? `<details class="doc"><summary>Bare primitive: every port and parameter, commented (for your own instance)</summary>
      <pre class="box code" id="blk_prim">${esc(b.out.primitive)}</pre><button data-copy="blk_prim">Copy</button></details>` : "";
  return (b.out.info ? `<div class="msg i">${esc(b.out.info)}</div>` : "") +
    codeBox(b.out.module ? "Instance (copy into your design)" : "Instance template: every port and parameter (copy into your design)", b.out.instance, "blk_inst") +
    `<div class="row"><button data-copy="blk_inst">Copy instance</button>` +
    (b.out.module ? `<button data-copy="blk_mod">Copy module</button><button class="primary" id="blk_add">Add ${esc(Object.keys(b.out.files)[0])} to the project</button>` : "") +
    `</div>` + (b.out.module ? codeBox("Module (wrapper with a simulation model)", b.out.module, "blk_mod") : "") + prim;
}

const PLL_DEF = { name: "pll", mhz: 96, lock: true, reset: false, half: false };
const BLK_DEF = { pll: { name: "pll", mhz: 96 }, hfosc: { name: "osc", mhz: 12 }, lfosc: { name: "lfosc" }, rgb: { name: "rgb_led", ma: 2 },
                  warmboot: { name: "reboot", target: "bootloader" } };

function blockForm(x) {
  const p = S.blk.params;
  if (x.id === "pll") {
    const v = (k) => p[k] ?? PLL_DEF[k];
    const on = (k) => { const y = v(k); return y === true || y === "true"; };
    const chk = (k, label, hint) => `<label class="optline"><input type="checkbox" data-bp="${k}"${on(k) ? " checked" : ""}>
      ${label}${hint ? ` <span class="muted">${hint}</span>` : ""}</label>`;
    return `<div class="opts"><div><label>Module name</label><input data-bp="name" value="${esc(v("name"))}"></div>
      <div><label>Output frequency clock_out (MHz, 16..275)</label><input data-bp="mhz" type="number" step="any" value="${esc(v("mhz"))}"></div></div>
      <p class="small muted">Input: the ${S.blk.data.fin} MHz oscillator (pin CLK). Examples: 96, 72, 60 (exact), 25.175 (VGA, gives 25.125).
        Logic on the iCE40UP5K rarely runs above 50 to 80 MHz: the Timing page tells.</p>
      <div class="pllgroups">
      <fieldset><legend>Outputs</legend>
        ${chk("lock", "locked", "(LOCK) 1 when the clock is stable")}
        ${chk("half", "clock_half", "half the frequency, in step (two-output PLL: SCK can then only be an output)")}
      </fieldset>
      <fieldset><legend>Control inputs</legend>
        ${chk("reset", "reset", "(RESETB) stop and restart the PLL")}
      </fieldset></div>`;
  }
  if (x.id === "hfosc") {
    const opts = S.blk.data.osc_options.map((f) => `<option value="${f}"${Number(p.mhz ?? 12) === f ? " selected" : ""}>${f} MHz</option>`).join("");
    return `<div class="opts"><div><label>Module name</label><input data-bp="name" value="${esc(p.name ?? "osc")}"></div>
      <div><label>Frequency (48 MHz / 1, 2, 4, 8)</label><select data-bp="mhz">${opts}</select></div>
      <div><label>&nbsp;</label><label style="color:var(--ink)"><input type="checkbox" data-bp="enable"${p.enable ? " checked" : ""}> enable input</label></div></div>`;
  }
  if (x.id === "lfosc") {
    return `<div class="opts"><div><label>Module name</label><input data-bp="name" value="${esc(p.name ?? "lfosc")}"></div></div>`;
  }
  if (x.id === "rgb") {
    const ma = [2, 4, 6, 8, 10, 12].map((m) => `<option value="${m}"${Number(p.ma ?? 2) === m ? " selected" : ""}>${m} mA${m <= 4 ? " (enough for this LED)" : ""}</option>`).join("");
    return `<div class="opts"><div><label>Module name</label><input data-bp="name" value="${esc(p.name ?? "rgb_led")}"></div>
      <div><label>Current per colour</label><select data-bp="ma">${ma}</select></div></div>
      <p class="small muted">Then, on the Pins page: led_r on LED_R, led_g on LED_G, led_b on LED_B.</p>`;
  }
  if (x.id === "warmboot") {
    const t = [["bootloader", "the USB bootloader (program without buttons)"], ["design", "this design again"], ["slot2", "the second design slot"],
               ["stub", "the boot stub (as at power-up)"]].map(([k, l]) => `<option value="${k}"${(p.target ?? "bootloader") === k ? " selected" : ""}>${esc(l)}</option>`).join("");
    return `<div class="opts"><div><label>Module name</label><input data-bp="name" value="${esc(p.name ?? "reboot")}"></div>
      <div><label>Start</label><select data-bp="target">${t}</select></div></div>
      <p class="small muted">The <span class="mono">reboot_dfu</span> template uses it: hold RESET 2 s to start the bootloader.</p>`;
  }
  return "";
}

async function loadBlocks() {
  try {
    S.blk.data = await api("/api/blocks");
    S.blk.list = await api("/api/memory/list");
  } catch (e) { S.blk.error = e.message; }
  if (S.tab === "blocks") { render(); generateBlock(); }
}

let blkTimer = null;
function generateBlock() {
  clearTimeout(blkTimer);
  blkTimer = setTimeout(async () => {
    const b = S.blk, x = b.data && b.data.blocks.find((y) => y.id === b.sel);
    if (!x || x.kind === "link") { b.out = null; return; }
    try {
      const params = Object.assign({}, BLK_DEF[x.id] || {}, b.params);
      b.out = await api("/api/blocks/generate", { id: x.id, params }); b.error = "";
    } catch (e) { b.out = null; b.error = e.message; }
    const box = $("#blk_out");
    if (box) box.innerHTML = blkOutHtml(); else if (S.tab === "blocks") render();
    const doc = $("#blk_doc");
    if (doc && x.kind === "generator") doc.innerHTML = docHtml(x);
    if (x.id === "pll" && b.out && b.out.freqs && b.out.freqs.clock_out !== b.lastFout && S.tab === "blocks" &&
        !document.activeElement.matches("input[type=number],input[type=text]")) {   // frequencies shown in the selects
      b.lastFout = b.out.freqs.clock_out;
      render();
    }
  }, 250);
}

// ------------------------------------------------------------------------------------------
// Memory page

const MEM_KINDS = [["sp", "Single-port RAM", "one address: read or write"], ["sdp", "Simple dual-port RAM", "write port + read port (FIFO, buffer)"],
                   ["tdp", "True dual-port RAM", "two read/write ports (built from logic on the iCE40)"], ["rom", "ROM", "contents from a file (tables, messages)"]];

function viewMemory() {
  if (!S.project) return needProject();
  const m = S.mem, p = m.params;
  const kinds = MEM_KINDS.map(([k, t, d]) => `<label style="color:var(--ink);margin:2px 0"><input type="radio" name="mk" data-mp="kind" value="${k}"${p.kind === k ? " checked" : ""}> <b>${t}</b> <span class="muted">${d}</span></label>`).join("");
  const lut = p.impl === "logic";
  const sel = (key, opts, val) => `<select data-mp="${key}">${opts.map(([v, t]) => `<option value="${v}"${String(val) === v ? " selected" : ""}>${t}</option>`).join("")}</select>`;
  const chk = (key, label, on, dis) => `<label style="color:var(--ink)"><input type="checkbox" data-mp="${key}"${on ? " checked" : ""}${dis ? " disabled" : ""}> ${label}</label>`;
  const modes = p.kind === "tdp" ? [["write_first", "write-first (new data out)"], ["no_change", "no-change (output kept)"]]
    : [["read_first", "read-first (old data out)"], ["write_first", "write-first (new data out)"], ["no_change", "no-change (output kept)"]];
  const bits = (Number(p.depth) || 0) * (Number(p.width) || 0);
  const form = `<div class="card"><h2>Memory</h2>${kinds}
    <div class="opts" style="margin-top:8px">
      <div><label>Module name</label><input data-mp="name" value="${esc(p.name)}"></div>
      <div><label>Depth (words)</label><input data-mp="depth" type="number" min="2" value="${esc(p.depth)}"></div>
      <div><label>Width (bits)</label><input data-mp="width" type="number" min="1" value="${esc(p.width)}"></div>
      <div><label>Built from</label>${sel("impl", [["auto", "automatic (cheapest)"], ["block", "block RAM (EBR)"], ["spram", "SPRAM (single-port, 16k x 16)"], ["logic", "flip-flops"]], p.impl)}</div>
      ${p.kind === "sp" || p.kind === "tdp" ? `<div><label>Read during a write</label>${sel("write_mode", modes, p.write_mode)}</div>` : ""}
    </div>
    <div class="small muted">${bits} bits${bits ? ` = ${(bits / 1024).toFixed(1)} kbit` : ""}; the FPGA has 30 × 4 kbit of block RAM (one write and one read port each)
      and 4 × 256 kbit of single-port SPRAM (no initial contents).</div>
    <div style="margin-top:6px">
      ${chk("out_reg", "output register (one more clock of latency, better timing)", p.out_reg, p.async_read)}
      ${chk("async_read", "combinational read (no clock; flip-flops only)", p.async_read, !lut || p.kind === "tdp")}
      ${p.kind === "sdp" || p.kind === "tdp" ? chk("two_clocks", "separate clocks for the two ports", p.two_clocks) : ""}
      ${chk("enable", "clock enable input", p.enable)}
      ${chk("init", "initial contents from a file (mem/NAME.hex)", p.init || p.kind === "rom", p.kind === "rom")}
      ${p.kind === "sdp" || p.kind === "tdp" ? chk("rw_check", "defined result when one port reads the address the other writes (costs logic)", p.rw_check) : ""}
    </div></div>`;
  const mine = m.list.filter((x) => x.kind === "memory");
  const list = mine.length ? `<div class="card"><h2>Memories in this project</h2>${mine.map((x) =>
    `<div class="row small"><span class="mono">${esc(x.file)}</span><span class="pill">${esc(x.params.kind)} ${x.params.depth}×${x.params.width}</span>
     <span class="spacer"></span><button class="small" data-editmem='${esc(JSON.stringify(x.params))}'>Edit</button></div>`).join("")}</div>` : "";
  return `<div class="grid2" style="grid-template-columns:minmax(380px,520px) 1fr"><div>${form}${list}</div>
    <div><div class="card"><h2>Cost</h2><div id="mem_cost">${memCostHtml()}</div></div><div class="card" id="mem_code">${memCodeHtml()}</div></div></div>`;
}

function memCostHtml() {
  const m = S.mem;
  if (m.error) return `<div class="msg e">${esc(m.error)}</div>`;
  if (!m.est || m.estimating) return '<p class="muted small">Estimating…</p>';
  const e = m.est, bram = e.used_bsram + e.bsram, sp = e.used_spram + e.spram;
  const bad = bram > e.total_bsram || sp > e.total_spram;
  const parts = [];
  if (e.bsram) parts.push(`${e.bsram} block RAM${e.bsram > 1 ? "s" : ""}`);
  if (e.spram) parts.push(`${e.spram} SPRAM${e.spram > 1 ? "s" : ""}`);
  if (!parts.length) parts.push("no RAM block: built from logic");
  if (e.luts || e.dffs) parts.push(`${e.luts} LUTs, ${e.dffs} flip-flops`);
  return `<div class="msg ${bad ? "e" : "i"}">This memory needs ${parts.join(", ")}.${bad ? " It does not fit together with the last build." : ""}</div>
    <table class="small restable"><tr><td>Block RAM</td><td class="mono">${e.bsram} + ${e.used_bsram} in the last build = ${bram} / ${e.total_bsram}</td></tr>
    <tr><td>SPRAM</td><td class="mono">${e.spram} + ${e.used_spram} in the last build = ${sp} / ${e.total_spram}</td></tr>
    <tr><td>Logic</td><td class="mono">${e.luts} LUTs, ${e.dffs} flip-flops</td></tr></table>
    <p class="small muted">Measured by synthesizing this memory alone with Yosys (the same mapping as in your design).</p>`;
}

function memCodeHtml() {
  const m = S.mem;
  if (!m.out) return "";
  return codeBox("Instance (copy into your design)", m.out.instance, "mem_inst") +
    `<div class="row"><button data-copy="mem_inst">Copy instance</button><button data-copy="mem_mod">Copy module</button>
     <button class="primary" id="mem_add">Add ${esc(Object.keys(m.out.files).join(" + "))} to the project</button></div>` +
    codeBox("Module (plain Verilog: simulates as it is)", m.out.module, "mem_mod");
}

function updateMemPanels() {
  const c = $("#mem_cost"), d = $("#mem_code");
  if (c) c.innerHTML = memCostHtml();
  if (d) d.innerHTML = memCodeHtml();
}

let memTimer = null;
function generateMemory() {
  clearTimeout(memTimer);
  S.mem.pending = true;
  memTimer = setTimeout(async () => {
    const m = S.mem;
    try { m.out = await api("/api/memory/generate", { params: m.params }); m.error = ""; }
    catch (e) { m.out = null; m.error = e.message; m.est = null; m.pending = false; updateMemPanels(); return; }
    m.estimating = true;
    updateMemPanels();
    const want = JSON.stringify(m.params);
    try { const e = await api("/api/memory/estimate", { params: m.params }); if (JSON.stringify(m.params) === want) m.est = e; }
    catch (e) { m.error = e.message; }
    m.estimating = false;
    m.pending = false;
    updateMemPanels();
  }, 500);
}

async function loadMemoryList() {
  S.mem.listLoaded = true;
  try { S.mem.list = await api("/api/memory/list"); } catch (e) { /* ignore */ }
  if (S.tab === "memory") render();
}

// ------------------------------------------------------------------------------------------
// events

document.addEventListener("click", (ev) => {
  const t = ev.target;
  const blk = t.closest("[data-blk]");
  if (blk) { S.blk.sel = blk.dataset.blk; S.blk.params = {}; S.blk.out = null; render(); generateBlock(); return; }
  const cp = t.closest("[data-copy]");
  if (cp) { const el = document.getElementById(cp.dataset.copy); if (el) copyText(el.textContent); return; }
  if (t.id === "blk_add" && S.blk.out) { addFiles(S.blk.out.files).then(loadBlocks); return; }
  if (t.id === "mem_add" && S.mem.out) { addFiles(S.mem.out.files).then(loadMemoryList); return; }
  const eb = t.closest("[data-editblk]");
  if (eb) { const m = JSON.parse(eb.dataset.editblk); S.blk.sel = m.kind; S.blk.params = m.params; render(); generateBlock(); return; }
  const em = t.closest("[data-editmem]");
  if (em) { S.mem.params = JSON.parse(em.dataset.editmem); render(); generateMemory(); }
});

document.addEventListener("toggle", (ev) => { if (ev.target.id === "blk_doc_d") S.blk.docOpen = ev.target.open; }, true);

function onParam(ev) {
  const t = ev.target;
  if (t.dataset.bp !== undefined) {
    S.blk.params[t.dataset.bp] = t.type === "checkbox" ? t.checked : t.value;
    if (ev.type === "change" && (t.type === "checkbox" || t.tagName === "SELECT")) render();   // options may appear / vanish
    generateBlock();
  } else if (t.dataset.mp !== undefined) {
    const p = S.mem.params, k = t.dataset.mp;
    p[k] = t.type === "checkbox" ? t.checked : (k === "depth" || k === "width") ? Number(t.value) : t.value;
    if (k === "kind") {
      if (p.kind === "tdp" && p.write_mode === "read_first") p.write_mode = "write_first";
      if (p.kind === "tdp") p.async_read = false;
    }
    if (k === "impl" && p.impl !== "logic") p.async_read = false;
    if (k === "impl" && p.impl === "spram") { p.kind = "sp"; p.init = false; p.two_clocks = false; if (p.write_mode === "read_first") p.write_mode = "no_change"; }
    if (ev.type === "change" && t.type !== "number" && t.type !== "text") render();   // options may appear / vanish
    generateMemory();
  }
}
document.addEventListener("change", onParam);
document.addEventListener("input", (ev) => { if (ev.target.type === "number" || ev.target.type === "text") onParam(ev); });
