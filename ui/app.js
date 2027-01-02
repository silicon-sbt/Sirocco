(function () {
  "use strict";

  var state = {
    status: null,
    action: "",
    lastActionError: "",
    traffic: null,
    nodes: null,
    setup: null,
    conflicts: null,
    conflictTimer: null,
    conflictBusy: false,
    conflictSeen: false,
    discover: null,
    coreJob: null,
    coreMsg: "",
    nat: null,
    natBusy: false,
    natNode: "",
    modeBusy: false,
    pendingMode: null,
    subs: null,
    subsBusy: false,
    hostsBusy: false,
    ctxItem: null,
    editItem: null,
    editSection: "",
    delPending: null,
    shareUrl: "",
    discovering: false,
    hostStatus: null,
    hostStatusSig: "",
    hostStatusTimer: null,
    hostStatusBusy: false,
    routed: false,
    subBusy: false,
    coreBusy: false,
    showOnboarding: false,
    setupBusy: false,
    logName: "relay",
    page: "dashboard",
    history: [],
    stepSig: "",
    lastStepper: null,
  };

  function $(id) { return document.getElementById(id); }
  function fmtBytes(n) {
    n = Number(n) || 0;
    if (n < 1024) return Math.round(n) + " B";
    var units = ["KB", "MB", "GB", "TB"];
    var i = -1;
    do { n = n / 1024; i++; } while (n >= 1024 && i < units.length - 1);
    return (n >= 100 ? n.toFixed(0) : n.toFixed(1)) + " " + units[i];
  }
  function fmtRate(n) { return fmtBytes(n) + "/s"; }
  function fmtClock(sec) {
    sec = Math.max(0, Math.floor(sec || 0));
    var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
    function p(x) { return (x < 10 ? "0" : "") + x; }
    return h > 0 ? h + ":" + p(m) + ":" + p(s) : p(m) + ":" + p(s);
  }
  function api(path, opts) {
    opts = opts || {};
    if (opts.timeout && typeof AbortController !== "undefined") {
      var ctl = new AbortController();
      var timer = setTimeout(function () { ctl.abort(); }, opts.timeout);
      var o = {};
      for (var k in opts) if (Object.prototype.hasOwnProperty.call(opts, k) && k !== "timeout") o[k] = opts[k];
      o.signal = ctl.signal;
      return fetch(path, o).then(function (r) {
        clearTimeout(timer);
        return r.json();
      }, function (e) {
        clearTimeout(timer);
        throw e;
      });
    }
    return fetch(path, opts).then(function (r) { return r.json(); });
  }
  function toast(msg, ms) {
    var el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    document.body.appendChild(el);
    setTimeout(function () { el.remove(); }, ms || 2600);
  }

  // 白名单目标：日志/数据目录、GitHub 下载页、官网下载页（后端 /api/open 也只认这几个）
  function openTarget(target) {
    api("/api/open", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ target: target })
    }).then(function (r) {
      if (r && r.error) toast("打开失败：" + r.error, 3500);
    }).catch(function (e) { toast("打开失败：" + e, 3500); });
  }

  /* ---------------- theme ---------------- */
  var THEME_KEY = "sirocco-theme";
  function applyTheme(t) {
    document.documentElement.setAttribute("data-theme", t);
    $("theme-label").textContent = t === "dark" ? "切换为浅色" : "切换为深色";
    try { localStorage.setItem(THEME_KEY, t); } catch (e) {}
    drawChart();
    drawSideChart();
  }
  (function initTheme() {
    var t = null;
    var m = /[?&]theme=(dark|light)/.exec(location.search);
    if (m) t = m[1];
    if (!t) { try { t = localStorage.getItem(THEME_KEY); } catch (e) {} }
    applyTheme(t || "dark");
  })();
  // 主题切换：从点击点圆形扩散到全屏（View Transitions API + clip-path；不支持/减少动效则直接切）
  function toggleTheme(ev) {
    var cur = document.documentElement.getAttribute("data-theme");
    var next = cur === "dark" ? "light" : "dark";
    var reduced = false;
    try { reduced = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches); } catch (e) {}
    if (!document.startViewTransition || reduced) { applyTheme(next); return; }
    var x = ev && typeof ev.clientX === "number" ? ev.clientX : 0;
    var y = ev && typeof ev.clientY === "number" ? ev.clientY : 0;
    if (!x && !y) {
      var r = $("theme-toggle").getBoundingClientRect();
      x = r.left + r.width / 2;
      y = r.top + r.height / 2;
    }
    var w = window.innerWidth || document.documentElement.clientWidth || 1280;
    var h = window.innerHeight || document.documentElement.clientHeight || 800;
    var radius = Math.hypot(Math.max(x, w - x), Math.max(y, h - y)) + 2;
    var root = document.documentElement;
    root.style.setProperty("--theme-x", x + "px");
    root.style.setProperty("--theme-y", y + "px");
    root.style.setProperty("--theme-r", radius + "px");
    try {
      document.startViewTransition(function () { applyTheme(next); });
    } catch (e) {
      applyTheme(next);
    }
  }
  $("theme-toggle").addEventListener("click", toggleTheme);

  /* ---------------- router ---------------- */
  var TITLES = {
    dashboard: "仪表盘", connect: "连接方式", subscriptions: "订阅", traffic: "流量", logs: "日志", settings: "设置"
  };
  var nodePicker = null, modePicker = null, openPicker = null;
  // 侧边栏切换：整个主内容区（含标题栏）从下方 + 完全透明极短滑入；用 WAAPI 单次动画，不靠 class/animationend，避免中断后残留或重播
  function animatePageEnter() {
    var mainEl = document.querySelector(".main");
    if (!mainEl || !mainEl.animate) return;
    try { if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return; } catch (e) {}
    try {
      mainEl.getAnimations().forEach(function (a) { try { a.cancel(); } catch (e) {} });
      var anim = mainEl.animate(
        [{ opacity: 0, transform: "translateY(10px)" }, { opacity: 1, transform: "translateY(0)" }],
        { duration: 140, easing: "cubic-bezier(.25,.46,.45,.94)" }
      );
      try { anim.id = "pageEnter"; } catch (e) {}
    } catch (e) {}
  }
  var navGliderReady = false;
  function moveNavGlider(instant) {
    // 侧栏高亮块：滑动到当前导航项（第一次/窗口变化时直接定位，不播动画）
    var nav = $("nav"), g = $("nav-glider");
    if (!nav || !g) return;
    var item = nav.querySelector(".nav-item.active");
    if (!item) { g.style.opacity = "0"; return; }
    if (instant || !navGliderReady) g.style.transition = "none";
    g.style.height = item.offsetHeight + "px";
    g.style.transform = "translateY(" + item.offsetTop + "px)";
    g.style.opacity = "1";
    if (instant || !navGliderReady) {
      navGliderReady = true;
      void g.offsetHeight;   // 强制 reflow，下一次切换才会走 transition
      g.style.transition = "";
    }
  }
  function route() {
    var page = (location.hash || "#dashboard").slice(1);
    if (!TITLES[page]) page = "dashboard";
    var prevPage = state.routed ? state.page : "";
    state.routed = true;
    state.page = page;
    var items = document.querySelectorAll(".nav-item");
    for (var i = 0; i < items.length; i++) {
      items[i].classList.toggle("active", items[i].getAttribute("data-page") === page);
    }
    var pages = document.querySelectorAll(".page");
    for (var j = 0; j < pages.length; j++) {
      pages[j].classList.toggle("active", pages[j].id === "page-" + page);
    }
    moveNavGlider(!prevPage);
    if (prevPage && prevPage !== page) animatePageEnter();
    $("page-title").textContent = TITLES[page];
    if (page === "logs") { logForceBottom = true; loadLogs(); }
    if (page === "dashboard") loadNodes();
    if (page === "subscriptions") loadSubs();
    if (page === "dashboard" || page === "connect" || page === "subscriptions" || page === "settings") loadSetup();
    if (page === "dashboard" || page === "connect") pollHostStatus();
    drawChart();
  }
  window.addEventListener("hashchange", route);
  window.addEventListener("resize", function () { moveNavGlider(true); });

  /* ---------------- action stepper (启动/停止 到哪一步) ---------------- */
  var stepperHold = false, stepperHoldTimer = null;
  function renderStepper(st, override) {
    var el = $("action-stepper");
    if (!el) return;
    var steps = [], cur = -1, stop = false;
    if (override) {
      steps = (override.steps || []).slice();
      cur = steps.length;
      stop = !!override.stop;
    } else if (st && st.action) {
      stepperHold = false;
      if (stepperHoldTimer) { clearTimeout(stepperHoldTimer); stepperHoldTimer = null; }
      steps = (st.action_steps && st.action_steps.length) ? st.action_steps.slice() : [];
      if (!steps.length) {   // 步骤表还没到：先不显示，别闪一下单段「启动中」
        el.hidden = true;
        state.stepSig = "";
        var f0 = $("stepper-fill");
        if (f0) f0.style.width = "0%";
        return;
      }
      cur = (typeof st.action_step === "number" && st.action_step >= 0) ? st.action_step : 0;
      if (cur > steps.length - 1) cur = steps.length - 1;
      stop = st.action === "stopping";
      state.lastStepper = { steps: steps, stop: stop };
    } else {
      if (stepperHold) return;           // 刚完成：保留一下「全部 ✓」再收起
      el.hidden = true;
      state.stepSig = "";
      var f1 = $("stepper-fill");
      if (f1) f1.style.width = "0%";
      return;
    }
    el.hidden = false;
    el.classList.toggle("stop", stop);
    // 一条连续进度条（不分段）：当前在第 cur 步 → 填到该步骤区域中心；全部完成 → 100%
    var pct = override ? 100 : Math.round(((cur + 0.5) / steps.length) * 100);
    var fill = $("stepper-fill");
    if (fill) fill.style.width = pct + "%";
    var sig = steps.join("|") + "#" + cur + (stop ? "S" : "") + (override ? "F" : "");
    if (sig === state.stepSig) return;
    state.stepSig = sig;
    var html = "";
    for (var i = 0; i < steps.length; i++) {
      var cls = override ? "done" : (i < cur ? "done" : (i === cur ? "cur" : "todo"));
      html += "<span class='stp " + cls + "'>" + esc(steps[i]) + "</span>";
    }
    $("stepper-labels").innerHTML = html;
  }
  function flashStepperDone() {
    var last = state.lastStepper;
    if (!last || !last.steps || !last.steps.length) return;
    stepperHold = true;
    if (stepperHoldTimer) clearTimeout(stepperHoldTimer);
    renderStepper(null, { steps: last.steps, stop: last.stop });
    stepperHoldTimer = setTimeout(function () {
      stepperHold = false;
      stepperHoldTimer = null;
      renderStepper(state.status);
    }, 700);
  }

  /* ---------------- status ---------------- */
  function renderStatus(st) {
    state.status = st;
    var running = !!st.running;
    var action = st.action || "";
    var busy = !!action;
    var actionMsg = st.action_message || "";
    var actionBase = (({ starting: "启动中", stopping: "停止中", restarting: "重启中" })[action] || "处理中");
    var actionLabel = actionBase + (actionMsg ? " · " + actionMsg : "") + "…";
    var pill = $("status-pill");
    pill.classList.toggle("on", running && !busy);
    $("status-text").textContent = busy ? actionLabel : (running ? "加速中" : "已停止");
    $("status-timer").textContent = fmtClock(st.uptime);
    $("btn-start").textContent = (action === "starting" || action === "restarting") ? "启动中…" : "启动任务";
    $("btn-stop").textContent = action === "stopping" ? "停止中…" : "停止运行";

    renderStepper(st);

    $("hero-state").textContent = busy ? (actionBase + "…") : (running ? "运行中" : "已停止");
    var comps = (st.components || []).map(function (c) {
      return c.component + (c.alive ? " ✓" : " ✕");
    }).join("  ");
    // 进行中：副标题显示当前步骤（刷新订阅 / 启动内核 / 启动中继 / 启动 DHCP 抢答 / 停止组件）
    $("hero-sub").textContent = (busy && actionMsg ? ("正在" + actionMsg + "…  ") : "") + (comps || "mihomo · 中继 · DHCP");

    var con = st.console || {};
    var cfg = st.config || {};
    var hosts = (state.setup && state.setup.hosts && state.setup.hosts.length) ? state.setup.hosts : (cfg.hosts || []);
    var conSet = hosts.length > 0 || !!(con.mac && con.mac !== "auto");
    var mode = cfg.mode || st.mode || "dhcp";
    var hostIps = hosts.map(function (h) { return h.ip; }).filter(Boolean);
    var hostMacs = hosts.map(function (h) { return h.mac; }).filter(Boolean);
    var hs = state.hostStatus;
    var onlineN = (hs && hs.byMac) ? (hs.online || 0) : null;
    $("card-console").textContent = hosts.length
      ? (onlineN != null ? ("在线 " + onlineN + " 台") : (hosts.length + " 台"))
      : (conSet ? (con.ip || "—") : "—");
    $("card-console-sub").textContent = hosts.length
      ? ((mode === "manual" ? "手动 IP · " : "DHCP · ") + hostMacs[0] + (hosts.length > 1 ? " 等 " + hosts.length + " 台" : ""))
      : (conSet ? ((mode === "manual" ? "手动 IP · " : "DHCP · ") + con.mac) : (mode === "manual" ? "手动 IP · 未配置" : "未配置"));

    var node = st.node || {};
    $("card-node").textContent = node.now || (node.pinned || "—");
    $("card-node-sub").textContent = node.pinned ? "已固定" : "自动选择";

    $("s-mode").textContent = mode === "manual" ? "手动 IP（主机手填）" : "自动 DHCP（主机零配置）";
    $("s-iface").textContent = cfg.interface || "—";
    $("s-pcip").textContent = cfg.pc_ip || "—";
    $("s-cip").textContent = hostIps.length ? hostIps.join(" / ") : (cfg.console_ip || "—");
    $("s-dns").textContent = cfg.dns_upstream || "—";
    $("s-socks").textContent = cfg.socks || "（直连）";
    $("s-ctrl").textContent = cfg.controller || "—";
    if (document.activeElement !== $("inject-mbps")) {
      $("inject-mbps").value = cfg.inject_mbps != null ? cfg.inject_mbps : "";
    }

    $("btn-start").disabled = running || busy;
    $("btn-stop").disabled = !running || busy;
    renderConnect();
  }

  function refreshHostCard() {
    var st = state.status;
    if (!st) return;
    var cfg = st.config || {};
    var hosts = (state.setup && state.setup.hosts && state.setup.hosts.length) ? state.setup.hosts : (cfg.hosts || []);
    var con = st.console || {};
    var conSet = hosts.length > 0 || !!(con.mac && con.mac !== "auto");
    var hs = state.hostStatus;
    var onlineN = (hs && hs.byMac) ? (hs.online || 0) : null;
    $("card-console").textContent = hosts.length
      ? (onlineN != null ? ("在线 " + onlineN + " 台") : (hosts.length + " 台"))
      : (conSet ? (con.ip || "—") : "—");
  }
  var statusBusy = false;
  var statusFail = 0;
  var fastPoll = null;
  function scheduleFastPoll() {
    // 动作进行中：每 240ms 快速拉一次状态，让「启动中 · 启动内核…」这类步骤和进度条看得见
    if (fastPoll) return;
    fastPoll = setTimeout(function () { fastPoll = null; pollStatus(); }, 240);
  }
  function pollStatus() {
    if (statusBusy) return;   // 上一次请求还没回来就不再发：慢的时候别让请求叠罗汉
    statusBusy = true;
    api("/api/status", { timeout: 8000 }).then(function (st) {
      statusBusy = false;
      statusFail = 0;
      var prev = state.action || "";
      var now = (st && st.action) || "";
      var err = (st && st.action_error) || "";
      state.action = now;
      renderStatus(st);
      if (prev && !now) {
        if (err) {
          toast("失败：" + err, 6500);
        } else {
          if (prev === "starting" || prev === "restarting") toast("启动完成");
          else if (prev === "stopping") toast("已停止");
          flashStepperDone();     // 进度条全部打勾 0.7s 再收起
        }
      } else if (!now && err && err !== state.lastActionError) {
        state.lastActionError = err;
        toast("失败：" + err, 6500);
      }
      if (!err) state.lastActionError = "";
      if (now) {
        scheduleFastPoll();
      } else if (fastPoll) {
        clearTimeout(fastPoll);
        fastPoll = null;
      }
    }).catch(function () {
      statusBusy = false;
      statusFail++;
      // 单次抖动不吓人：连续 2 次失败才显示「接口未响应」；下次成功 renderStatus 会自动恢复
      if (statusFail >= 2) $("status-text").textContent = "接口未响应";
    });
  }

  /* ---------------- traffic ---------------- */
  function latestRates(samples) {
    if (!samples || !samples.length) return { up: 0, down: 0 };
    return samples[samples.length - 1];
  }
  function renderTraffic(tr) {
    state.traffic = tr;
    var samples = tr.samples || [];
    var last = latestRates(samples);
    $("card-speed").textContent = "↓ " + fmtRate(last.down);
    $("card-speed-up").textContent = "↑ " + fmtRate(last.up);
    $("tile-up").textContent = fmtRate(last.up);
    $("tile-down").textContent = fmtRate(last.down);
    $("tile-conns").textContent = tr.active || 0;
    $("tile-up-total").textContent = fmtBytes(tr.total_up);
    $("tile-down-total").textContent = fmtBytes(tr.total_down);
    $("tile-mem").textContent = (tr.mem_mb || 0) + " MB";
    $("t-up").textContent = fmtBytes(tr.total_up);
    $("t-down").textContent = fmtBytes(tr.total_down);
    $("t-conns").textContent = tr.active || 0;
    $("t-mem").textContent = (tr.mem_mb || 0) + " MB";
    $("chart-meta").textContent = "采样 " + samples.length + " 点 · 每秒 1 次";
    $("side-up").textContent = fmtRate(last.up);
    $("side-down").textContent = fmtRate(last.down);
    $("side-mem").textContent = (tr.mem_mb || 0) + " MB";
    drawChart();
    drawSideChart();
  }
  var trafficBusy = false;
  function pollTraffic() {
    if (trafficBusy) return;
    trafficBusy = true;
    api("/api/traffic", { timeout: 8000 }).then(function (d) {
      trafficBusy = false;
      renderTraffic(d);
    }).catch(function () { trafficBusy = false; });
  }

  /* ---------------- chart ---------------- */
  function drawChart() {
    var canvas = $("traffic-chart");
    if (!canvas) return;
    var rect = canvas.getBoundingClientRect();
    if (!rect.width) return;
    var dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var W = rect.width, H = rect.height;
    ctx.clearRect(0, 0, W, H);

    var styles = getComputedStyle(document.documentElement);
    var cBorder = styles.getPropertyValue("--border").trim() || "#26272c";
    var cMuted = styles.getPropertyValue("--muted").trim() || "#8b8d96";
    var cUp = styles.getPropertyValue("--up").trim() || "#f5b74a";
    var cDown = styles.getPropertyValue("--down").trim() || "#3b82f6";

    var samples = (state.traffic && state.traffic.samples) || [];
    var WINDOW = 60;
    samples = samples.slice(-WINDOW);
    var padL = 44, padR = 8, padT = 10, padB = 20;
    var plotW = Math.max(10, W - padL - padR);
    var plotH = Math.max(10, H - padT - padB);

    var maxV = 1024;
    for (var i = 0; i < samples.length; i++) {
      maxV = Math.max(maxV, samples[i].up || 0, samples[i].down || 0);
    }
    maxV = maxV * 1.15;

    ctx.strokeStyle = cBorder;
    ctx.lineWidth = 1;
    ctx.font = "10px Consolas, monospace";
    ctx.fillStyle = cMuted;
    for (var g = 0; g <= 4; g++) {
      var y = padT + (plotH * g) / 4;
      ctx.beginPath();
      ctx.moveTo(padL, Math.round(y) + 0.5);
      ctx.lineTo(padL + plotW, Math.round(y) + 0.5);
      ctx.stroke();
      var val = maxV * (1 - g / 4);
      ctx.fillText(fmtBytes(val), 4, y + 3.5);
    }
    for (var v = 0; v <= 6; v++) {
      var x = padL + (plotW * v) / 6;
      ctx.beginPath();
      ctx.moveTo(Math.round(x) + 0.5, padT);
      ctx.lineTo(Math.round(x) + 0.5, padT + plotH);
      ctx.stroke();
    }

    function series(key, color, fill) {
      if (!samples.length) return;
      var pts = [];
      for (var i2 = 0; i2 < samples.length; i2++) {
        var x2 = padL + plotW * (i2 / Math.max(1, WINDOW - 1));
        var y2 = padT + plotH * (1 - (samples[i2][key] || 0) / maxV);
        pts.push([x2, y2]);
      }
      if (fill) {
        var grad = ctx.createLinearGradient(0, padT, 0, padT + plotH);
        grad.addColorStop(0, color + "55");
        grad.addColorStop(1, color + "00");
        ctx.beginPath();
        ctx.moveTo(pts[0][0], padT + plotH);
        for (var k = 0; k < pts.length; k++) ctx.lineTo(pts[k][0], pts[k][1]);
        ctx.lineTo(pts[pts.length - 1][0], padT + plotH);
        ctx.closePath();
        ctx.fillStyle = grad;
        ctx.fill();
      }
      ctx.beginPath();
      ctx.lineWidth = 1.6;
      ctx.strokeStyle = color;
      for (var m2 = 0; m2 < pts.length; m2++) {
        if (m2 === 0) ctx.moveTo(pts[m2][0], pts[m2][1]);
        else ctx.lineTo(pts[m2][0], pts[m2][1]);
      }
      ctx.stroke();
    }

    series("down", cDown, true);
    series("up", cUp, false);

    ctx.fillStyle = cMuted;
    if (samples.length) {
      var t0 = samples[0].t, t1 = samples[samples.length - 1].t;
      function clock(ts) {
        var d = new Date(ts * 1000);
        return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2);
      }
      ctx.fillText(clock(t0), padL, H - 5);
      var mid = clock(Math.round((t0 + t1) / 2));
      ctx.fillText(mid, padL + plotW / 2 - ctx.measureText(mid).width / 2, H - 5);
      var label = clock(t1);
      ctx.fillText(label, padL + plotW - ctx.measureText(label).width, H - 5);
    }
  }
  function drawSideChart() {
    var canvas = $("side-chart");
    if (!canvas) return;
    var rect = canvas.getBoundingClientRect();
    if (!rect.width) return;
    var dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(rect.width * dpr);
    canvas.height = Math.round(rect.height * dpr);
    var ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    var W = rect.width, H = rect.height;
    ctx.clearRect(0, 0, W, H);
    var styles = getComputedStyle(document.documentElement);
    var cUp = styles.getPropertyValue("--up").trim() || "#f5b74a";
    var cDown = styles.getPropertyValue("--down").trim() || "#3b82f6";
    var cBorder = styles.getPropertyValue("--border").trim() || "#26272c";
    ctx.strokeStyle = cBorder;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, H - 0.5);
    ctx.lineTo(W, H - 0.5);
    ctx.stroke();
    var samples = ((state.traffic && state.traffic.samples) || []).slice(-60);
    if (!samples.length) return;
    var maxV = 1024;
    for (var i = 0; i < samples.length; i++) maxV = Math.max(maxV, samples[i].up || 0, samples[i].down || 0);
    maxV = maxV * 1.2;
    function line(key, color) {
      ctx.beginPath();
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = color;
      for (var k = 0; k < samples.length; k++) {
        var x = samples.length === 1 ? W : W * (k / (samples.length - 1));
        var y = H - 4 - (H - 8) * ((samples[k][key] || 0) / maxV);
        if (k === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.stroke();
    }
    line("down", cDown);
    line("up", cUp);
  }
  window.addEventListener("resize", function () { drawChart(); drawSideChart(); });

  /* ---------------- onboarding / setup ---------------- */
  function modeLabel(mode) {
    return ({
      subscription: "订阅缓存", bundled: "本地订阅缓存", verge: "Clash Verge 订阅",
      explicit: "手动 profile", none: "未配置"
    })[mode] || mode || "—";
  }

  function loadSetup(force) {
    if (state.setupBusy && !force) return;
    state.setupBusy = true;
    api("/api/setup").then(function (data) {
      state.setupBusy = false;
      if (data.error) { toast("读取设置失败：" + data.error); return; }
      state.setup = data;
      renderSetup(data);
      if (data.discover && data.discover.running) {
        state.discovering = true;
        pollDiscover();
      } else if (data.discover) {
        state.discover = data.discover;
        renderDiscover();
      }
      if (data.core_job && data.core_job.running) {
        state.coreJob = data.core_job;
        state.coreBusy = true;
        pollCore();
      }
      if (data.npcap_job && data.npcap_job.running) {
        if (state.npcapTimer) clearTimeout(state.npcapTimer);
        state.npcapTimer = setTimeout(function () { state.npcapTimer = null; loadSetup(true); }, 1500);
      }
      renderSystem();
      renderConnect();
    }).catch(function (e) {
      state.setupBusy = false;
    });
  }

  function modePickerGroups() {
    return [{ label: "", options: [
      { value: "dhcp", name: "自动 · DHCP 抢答",
        sub: "主机零配置：连同一 WiFi 即用，PC 自动下发网关 / DNS",
        btnHtml: "<span class='opt-name'>自动 · DHCP 抢答</span><span class='badge'>主机零配置</span>" },
      { value: "manual", name: "手动 IP",
        sub: "主机手填 IP / 掩码 / 网关 / DNS（PC 不跑 DHCP 抢答）",
        btnHtml: "<span class='opt-name'>手动 IP</span><span class='badge'>主机手填 4 行</span>" }
    ]}];
  }

  function renderModePicker(mode) {
    if (!modePicker) return;
    modePicker.set(modePickerGroups(), mode, { disabled: !!state.modeBusy });
  }

  function renderConnect() {
    var s = state.setup;
    if (!s) return;
    var net = s.network || {};
    var mode = state.pendingMode || net.mode || s.mode || "dhcp";
    var st = state.status || {};
    var cfg = st.config || {};
    renderModePicker(mode);
    $("connect-mode-badge").textContent = mode === "manual" ? "手动 IP" : "自动 DHCP";
    $("mode-dhcp").hidden = mode !== "dhcp";
    $("mode-manual").hidden = mode !== "manual";
    $("connect-summary").textContent = state.modeBusy ? "正在切换…" : (mode === "manual" ? "主机手填 IP / 网关 / DNS" : "DHCP 自动下发 → PC 网关");
    $("s-mode").textContent = mode === "manual" ? "手动 IP（主机手填）" : "自动 DHCP（主机零配置）";

    var con = s.console || {};
    var hosts = setupHosts();
    var consoleMac = hosts.length ? hosts[0].mac : (con.mac && con.mac !== "auto" ? con.mac : "");
    var consoleIp = hosts.length ? hosts[0].ip : (con.ip || net.console_ip || "");
    var pcIp = net.pc_ip || cfg.pc_ip || "";
    var gw = net.gateway || pcIp;
    var dns = net.dns || pcIp;
    var mask = net.subnet_mask || "255.255.255.0";
    var lease = net.lease_seconds || cfg.lease_seconds || 300;
    var macs = hosts.map(function (h) { return h.mac; });
    var ips = hosts.map(function (h) { return h.ip; }).filter(Boolean);

    $("d-mac").textContent = macs.length ? macs.join(" / ") : "未添加";
    $("d-ip").textContent = ips.length ? ips.join(" / ") : "—";
    $("d-gw").textContent = gw ? (gw + " / " + dns) : "—";
    $("d-pcip").textContent = pcIp || "—";
    $("d-lease").textContent = lease + " 秒（自动续租）";
    $("d-lease2").textContent = lease + " 秒";

    if (document.activeElement !== $("m-console-ip")) $("m-console-ip").value = consoleIp || "";
    if (document.activeElement !== $("m-subnet-mask")) $("m-subnet-mask").value = mask;
    if (document.activeElement !== $("m-dns-upstream")) $("m-dns-upstream").value = net.dns_upstream || "";
    $("m-gateway").textContent = gw || "—";
    $("m-dns").textContent = dns || "—";
    $("m-pcip").textContent = pcIp || "—";
    $("m-cip-note").textContent = ips.length ? ips.join(" / ") : "—";

    var extra = $("m-extra-hosts");
    if (extra) {
      var others = hosts.slice(1);
      if (others.length) {
        extra.hidden = false;
        extra.innerHTML = others.map(function (h) {
          return "<div class='m-extra-row'><b>" + esc(h.label) + "</b><span class='mono'>" + esc(h.mac) + "</span><span>静态 IP 填</span><b class='mono'>" + esc(h.ip || "—") + "</b></div>";
        }).join("");
      } else {
        extra.hidden = true;
        extra.innerHTML = "";
      }
    }

    var meta = [];
    if (hosts.length) {
      meta.push("已添加 " + hosts.length + " 台主机：" + hosts.map(function (h) { return h.mac + " → " + h.ip; }).join("；"));
    } else {
      meta.push("还没有主机，点「发现主机」扫描当前网络并添加。");
    }
    meta.push(mode === "manual" ? "手动 IP：ARP 扫描当前网络" : "DHCP 模式：ARP + 听 DHCP");
    $("dash-console-meta").textContent = meta.join(" · ");
    $("dash-discover-hint").textContent = mode === "manual"
      ? "点「发现主机」扫描当前网络下的所有设备（ARP + ARP 缓存，约 2–3 秒）；在弹窗里点「添加」把主机加入列表，再点「取消」移出；每台主机分配一个 .200–.250 的 IP，然后在主机上按各自 IP 填好掩码 / 网关 / DNS 并连上 WiFi。"
      : "点「发现主机」扫描当前网络下的所有设备：ARP 扫全域（约 2 秒）+ ARP 缓存 + 被动听 10 秒 DHCP（主机重连 WiFi 时也会出现）；在弹窗里点「添加」把主机加入列表，已添加的按钮变「取消」，再点一下移出。每台主机会分到一个 .200–.250 的 IP。";
    renderHosts();
  }

  function renderSystem() {
    var s = state.setup;
    if (!s) return;
    var sys = s.system || {};
    $("s-os").textContent = sys.os || "—";
    $("s-python").textContent = sys.python || "—";
    $("s-speed").textContent = sys.link_speed || "—";
    $("s-corever").textContent = (sys.mihomo || "—") + (sys.mihomo_bundled ? "（自带）" : "");
    $("s-npcap").textContent = s.npcap ? "已安装" : "未安装（必需）";
    $("s-npcap2").textContent = s.npcap ? "已安装" : "未安装";
    var npJob = s.npcap_job || {};
    var npBtn = $("btn-install-npcap2");
    if (npBtn) {
      npBtn.hidden = !!s.npcap;
      npBtn.disabled = !!npJob.running;
      npBtn.textContent = npJob.running ? "正在准备 Npcap 安装包…" : "一键下载并安装";
    }
    if ($("s-version")) $("s-version").textContent = s.version ? ("v" + s.version) : "—";
    if (s.version && $("app-version")) $("app-version").textContent = "v" + s.version + " · GPL-3.0";
    var prof = s.profile || {};
    $("s-profile").textContent = prof.exists ? (prof.source + " · " + modeLabel(prof.mode)) : "未配置";
    var sub = s.subscription || {};
    $("s-sub").textContent = sub.exists
      ? (sub.proxies + " 个节点 / " + sub.groups + " 个策略组 / " + sub.rules + " 条规则 · " + (sub.updated_at || ""))
      : "未导入";
    var core = s.core || {};
    $("s-core").textContent = core.found ? (core.path + (core.version ? "  (" + core.version + ")" : "")) : "未找到";
    $("s-geodata").textContent = core.geodata_ok ? "齐全" : ("缺少 " + (core.geodata_missing || []).join(" / "));
  }

  function setStepDone(id, done, stateText) {
    var el = $(id);
    if (el) el.classList.toggle("done", !!done);
    var st = $(id + "-state");
    if (st) st.textContent = stateText || (done ? "已就绪" : "待完成");
  }

  function renderConflict(c) {
    var el = $("net-conflict");
    if (!el) return;
    c = c || state.conflicts || {};
    var ws = c.warnings || [];
    if (!ws.length) { el.hidden = true; el.innerHTML = ""; return; }
    el.hidden = false;
    el.innerHTML = "<span><b>TUN / DNS 冲突</b>　" + esc(ws.join(" ")) +
      "<span class='conflict-live' title='前端每 2 秒请求 /api/conflicts 现测'>实时检测 · 每 2 秒刷新</span></span>";
  }
  function pollConflicts() {
    if (state.conflictBusy) return;
    state.conflictBusy = true;
    api("/api/conflicts").then(function (res) {
      state.conflictBusy = false;
      if (!res || res.error || !res.conflicts) return;
      var had = !!(state.conflicts && (state.conflicts.warnings || []).length);
      state.conflicts = res.conflicts;
      renderConflict(state.conflicts);
      var now = (state.conflicts.warnings || []).length > 0;
      if (had && !now && state.conflictSeen) toast("TUN 已关闭，网络冲突解除（实时检测）", 2800);
      state.conflictSeen = true;
    }).catch(function () { state.conflictBusy = false; });
  }
  function startConflictPoll() {
    if (state.conflictTimer) return;
    pollConflicts();
    state.conflictTimer = setInterval(function () {
      if (document.hidden) return;
      pollConflicts();
    }, 2000);
  }
  function renderSetup(s) {
    if (s && s.conflicts && !state.conflicts) state.conflicts = s.conflicts;
    renderConflict(state.conflicts || (s && s.conflicts));
    var adapters = s.adapters || [];
    var sel = $("setup-iface");
    var cur = (s.adapter && s.adapter.name) || "";
    if (sel.options.length !== adapters.length || sel.getAttribute("data-cur") !== cur) {
      sel.innerHTML = "";
      adapters.forEach(function (a) {
        var opt = document.createElement("option");
        opt.value = a.name;
        opt.textContent = a.name + " · " + (a.ip || "无 IP") + (a.link_speed ? " · " + a.link_speed : "");
        sel.appendChild(opt);
      });
      sel.setAttribute("data-cur", cur);
      if (cur) sel.value = cur;
    }
    if (!adapters.length) {
      sel.innerHTML = "<option value=''>（未检测到可用网卡）</option>";
    }
    var adapterDone = !!(s.adapter && s.adapter.name);
    setStepDone("step-adapter", adapterDone, adapterDone ? "已就绪" : "待完成");
    var an = $("setup-iface-note");
    if (s.resolve_error) {
      an.textContent = "解析失败：" + s.resolve_error;
    } else if (adapterDone) {
      an.textContent = (s.adapter.description || "") + " · 本机 " + (s.adapter.ip || "—") +
        " · 加速时主机的网关 / DNS 会指向这个地址。";
    } else {
      an.textContent = "没有找到已连接、有 IPv4 与默认路由的物理网卡。";
    }

    var con = s.console || {};
    var conDone = !!con.configured;
    setStepDone("step-console", conDone, conDone ? "已就绪" : "待发现");
    var manual = (s.mode || (s.network && s.network.mode)) === "manual";
    if (conDone) {
      $("discover-status").textContent = "当前主机：" + con.mac + " → " + (manual ? "手动 IP " : "租约 ") + (con.ip || (manual ? "自动" : "自动"));
    } else if (!state.discovering) {
      $("discover-status").textContent = manual
        ? "还没有主机 MAC。手动 IP 模式靠 ARP 扫描：先在主机上填好 IP/网关/DNS 连上 WiFi，再点「发现主机」。"
        : "还没有主机 MAC。点「发现主机」；找不到就在主机上重连一次 WiFi 再试。";
    }

    var prof = s.profile || {};
    var subDone = !!prof.exists;
    setStepDone("step-subscription", subDone, subDone ? "已就绪" : "待导入");
    var sub = s.subscription || {};
    var note = $("setup-sub-note");
    if (subDone) {
      var txt = "当前生效：" + (prof.source || "—") + "（" + modeLabel(prof.mode) + "）";
      if (sub.exists) {
        txt += "\n缓存 " + sub.proxies + " 个节点 / " + sub.groups + " 个策略组 / " + sub.rules + " 条规则，更新于 " + (sub.updated_at || "—") + "。";
      }
      note.textContent = txt;
    } else if (sub.exists) {
      note.textContent = "已有订阅缓存（" + sub.proxies + " 个节点），但当前 profile 没有指向它；点「导入」或选择上面的来源。";
    } else {
      note.textContent = "还没有订阅。粘贴 Clash 订阅链接（机场页面一般有「复制订阅地址」），或展开下面从 Clash Verge 导入。";
    }
    $("btn-import-verge").hidden = !s.verge_subscription_available;

    var core = s.core || {};
    var coreDone = !!(core.found && core.geodata_ok && s.npcap);
    setStepDone("step-core", coreDone, coreDone ? "已就绪" : "待完成");
    var cn = $("setup-core-note");
    if (core.found) {
      cn.textContent = "mihomo " + (core.version || "") + " · " + (core.bundled ? "自带（core/）" : core.path) +
        (core.geodata_ok ? " · geodata 齐全" : " · geodata 缺少 " + (core.geodata_missing || []).join(" / "));
    } else {
      cn.textContent = "未找到 mihomo 内核。点「一键下载内核」会从 GitHub 官方 release 下载到 core/（约 60 MB）。";
    }
    $("btn-install-core").hidden = !!(core.found && core.geodata_ok);
    $("btn-install-core").disabled = !!state.coreBusy;
    $("btn-install-core").textContent = state.coreBusy ? "下载中…" : "一键下载内核";
    if (state.coreJob && state.coreJob.running && state.coreJob.message) {
      cn.textContent = state.coreJob.message;
    } else if (state.coreJob && state.coreJob.error) {
      cn.textContent = "内核下载失败：" + state.coreJob.error;
    }
    var npcapJob = s.npcap_job || {};
    var npcapBusy = !!npcapJob.running;
    $("setup-npcap-row").hidden = !!s.npcap;
    $("btn-install-npcap").textContent = npcapBusy ? "正在准备 Npcap 安装包…" : "一键下载并安装 Npcap";
    $("btn-install-npcap").disabled = npcapBusy;
    var npnote = "";
    if (!s.npcap) {
      if (npcapBusy) npnote = npcapJob.message || "正在下载 Npcap 安装包…";
      else if (npcapJob.done && npcapJob.error) npnote = "Npcap 下载/启动失败：" + npcapJob.error;
      else if (npcapJob.done && npcapJob.message) npnote = npcapJob.message;
      else npnote = "未检测到 Npcap（抓帧注入依赖它，不随 Sirocco 分发）。点左边按钮会自动从 npcap.com 下载官方安装包并打开安装向导（需要管理员权限），装完点「刷新」。";
    }
    $("setup-npcap-note").textContent = npnote;

    var missing = s.missing || [];
    var stepsOk = [adapterDone, conDone, subDone, core.found].filter(Boolean).length;
    $("setup-progress").textContent = stepsOk + " / 4";
    var warn = $("setup-warn");
    var warnText = [];
    if (s.resolve_error) warnText.push("配置解析失败：" + s.resolve_error);
    if (!s.npcap) warnText.push("未安装 Npcap，无法启动加速。");
    if (warnText.length) {
      warn.hidden = false;
      warn.textContent = warnText.join(" ");
    } else {
      warn.hidden = true;
    }

    var show = !s.ready || state.showOnboarding;
    $("onboarding").hidden = !show;
    $("btn-setup-close").hidden = !(state.showOnboarding && s.ready);
    renderDiscover();
    renderConnect();
  }

  /* ---------------- discover devices & scan modal ---------------- */
  var discoverTimer = null;
  var hostRenderSig = "";  // renderHosts 签名：内容没变就不重建 DOM（renderConnect 每 1.5s 会调它，重建会重置“确认删除”/focus 并造成无谓闪烁）

  function normMac(m) {
    return String(m || "").trim().toLowerCase().replace(/-/g, ":");
  }
  function fmtTime(ts) {
    ts = Number(ts) || 0;
    if (!ts) return "—";
    var d = new Date(ts * 1000);
    function p(x) { return (x < 10 ? "0" : "") + x; }
    return p(d.getHours()) + ":" + p(d.getMinutes()) + ":" + p(d.getSeconds());
  }
  function setDiscoverButtons(disabled) {
    ["btn-discover", "btn-discover-dash"].forEach(function (id) {
      var el = $(id);
      if (el) el.disabled = disabled;
    });
  }
  function currentDiscoverList() {
    if (state.discover && ((state.discover.found || []).length || state.discover.running || state.discover.done || state.discover.error)) return state.discover;
    if (state.setup && state.setup.discover) return state.setup.discover;
    return {};
  }
  function setupHosts() {
    var s = state.setup || {};
    var list = [];
    var src = s.hosts;
    if ((!src || !src.length) && s.network && s.network.hosts) src = s.network.hosts;
    if (src && src.length) {
      src.forEach(function (h, idx) {
        if (h && h.mac) list.push({ mac: normMac(h.mac), ip: h.ip || "", label: h.label || ("主机" + (idx + 1)) });
      });
    }
    if (!list.length) {
      var con = s.console || {};
      if (con.mac && con.mac !== "auto") list.push({ mac: normMac(con.mac), ip: con.ip || "", label: "主机1" });
    }
    return list;
  }
  function hostDeviceList() {
    var hosts = setupHosts();
    var found = (currentDiscoverList().found || []);
    var byMac = {};
    found.forEach(function (d) { byMac[normMac(d.mac)] = d; });
    var live = (state.hostStatus && state.hostStatus.byMac) || {};
    return hosts.map(function (h, idx) {
      var mac = normMac(h.mac);
      var hit = byMac[mac];
      var lv = live[mac];
      return {
        label: h.label || ("主机" + (idx + 1)),
        mac: mac,
        ip: h.ip || "",
        scannedIp: hit ? (hit.ip || "") : "",
        vendor: hit ? (hit.vendor || "") : "",
        // 实时 ARP 探测优先（online/cached/offline）；还没拿到时沿用上次扫描结果
        live: lv ? (lv.state || "") : "",
        online: lv ? (lv.state === "online") : !!(hit && hit.online !== false),
        cached: lv ? (lv.state === "cached") : !!(hit && hit.online === false),
        console: !!(hit && hit.console),
        found: !!hit,
        host: true
      };
    });
  }
  function scanDeviceList() {
    var found = (currentDiscoverList().found || []).slice();
    found.sort(function (a, b) {
      if (!!a.console !== !!b.console) return a.console ? -1 : 1;
      if (!!a.ip !== !!b.ip) return a.ip ? -1 : 1;
      return String(a.ip || "").localeCompare(String(b.ip || ""));
    });
    var hosts = setupHosts();
    var hostMap = {};
    hosts.forEach(function (h, idx) { hostMap[normMac(h.mac)] = { label: h.label || ("主机" + (idx + 1)), ip: h.ip || "" }; });
    var net = (state.setup && state.setup.network) || {};
    var routerIp = net.router || "";
    var pcMac = normMac(net.pc_mac || "");
    return found.filter(function (d) { return normMac(d.mac) !== pcMac; }).map(function (d) {
      var mac = normMac(d.mac);
      var h = hostMap[mac] || null;
      return {
        mac: mac,
        ip: d.ip || "",
        source: d.source || "",
        vendor: d.vendor || "",
        online: d.online !== false,
        cached: !!d.cached || d.online === false,
        console: !!d.console,
        isHost: !!h,
        hostLabel: h ? h.label : "",
        hostIp: h ? h.ip : "",
        isRouter: !!(routerIp && d.ip === routerIp)
      };
    });
  }
  function renderHosts() {
    var box = $("host-list");
    if (!box) return;
    var s = state.setup || {};
    if (!s.network) return;
    var st = currentDiscoverList();
    var list = hostDeviceList();
    // 内容签名不变就直接返回：避免每 1.5s 全量重建主机行（会打断 hover/“确认删除”并让状态 pill 闪）
    var sig = JSON.stringify([list, !!st.running, !!st.done, st.scanned_at || 0, !!state.discovering]);
    if (sig === hostRenderSig) return;
    hostRenderSig = sig;
    box.innerHTML = "";
    if (!list.length) {
      box.innerHTML = "<div class='host-empty'>还没有主机。点「发现主机」扫描当前网络下的设备，在弹窗里点「添加」；已添加的主机会显示在这里，可以随时删除。</div>";
    } else {
      list.forEach(function (d) {
        var row = document.createElement("div");
        row.className = "host-row";
        var num = document.createElement("span");
        num.className = "host-num";
        num.textContent = d.label;
        row.appendChild(num);
        var mac = document.createElement("span");
        mac.className = "host-mac mono";
        mac.textContent = d.mac;
        row.appendChild(mac);
        var ip = document.createElement("span");
        ip.className = "host-ip mono";
        ip.textContent = "→ " + (d.ip || "—");
        row.appendChild(ip);
        if (d.console) {
          var tg = document.createElement("span");
          tg.className = "host-tag";
          tg.textContent = d.vendor || "游戏主机";
          row.appendChild(tg);
        }
        var sp = document.createElement("span");
        sp.className = "spacer";
        row.appendChild(sp);
        var pill = document.createElement("span");
        var cls, txt;
        if (d.live === "online" || (!d.live && d.online)) { cls = "online"; txt = "在线"; }
        else if (d.live === "cached" || (!d.live && d.cached)) { cls = "cached"; txt = "缓存"; }
        else if (d.live === "offline") { cls = "offline"; txt = "离线"; }
        else { cls = st.done ? "offline" : "locked"; txt = st.done ? "离线" : "已锁定"; }
        pill.className = "host-pill " + cls;
        pill.textContent = txt;
        row.appendChild(pill);
        var del = document.createElement("button");
        del.type = "button";
        del.className = "host-del";
        del.textContent = "删除";
        del.title = "从主机列表移除（不会改 Clash Verge / 主机设置）";
        del.addEventListener("click", function (ev) {
          ev.stopPropagation();
          if (state.hostsBusy) return;
          if (del.getAttribute("data-armed") !== "1") {
            del.setAttribute("data-armed", "1");
            del.classList.add("danger");
            del.textContent = "确认删除";
            setTimeout(function () {
              if (del.isConnected) { del.removeAttribute("data-armed"); del.classList.remove("danger"); del.textContent = "删除"; }
            }, 2800);
            return;
          }
          del.disabled = true;
          removeHost(d.mac, d.label);
        });
        row.appendChild(del);
        box.appendChild(row);
      });
    }
    var meta = $("host-scan-meta");
    if (meta) {
      var running = !!(state.discovering || st.running);
      if (running) meta.textContent = "扫描中… 已发现 " + ((st.found || []).length) + " 台";
      else if (st.scanned_at) meta.textContent = "上次扫描 " + fmtTime(st.scanned_at) + " · 共 " + ((st.found || []).length) + " 台";
      else meta.textContent = "";
    }
  }
  function pollHostStatus() {
    if (state.hostStatusTimer) { clearTimeout(state.hostStatusTimer); state.hostStatusTimer = null; }
    if (document.hidden || state.hostStatusBusy) return;
    if (state.page !== "dashboard" && state.page !== "connect") return;
    state.hostStatusBusy = true;
    api("/api/host-status", { timeout: 6000 }).then(function (d) {
      state.hostStatusBusy = false;
      if (d && d.ok) {
        var by = {};
        (d.hosts || []).forEach(function (h) { by[normMac(h.mac)] = h; });
        // 只有状态真的变化才重绘（未变时不动 DOM：避免每 2 秒重建主机行造成闪烁/按钮状态被重置）
        var sig = (d.hosts || []).map(function (h) { return normMac(h.mac) + ":" + (h.state || ""); }).join("|") + "#" + (d.online || 0);
        var changed = sig !== state.hostStatusSig;
        state.hostStatusSig = sig;
        state.hostStatus = { byMac: by, online: d.online || 0, total: (d.hosts || []).length, ts: d.checked_at || 0 };
        if (changed) {
          if (state.page === "connect") renderHosts();
          if (state.page === "dashboard") refreshHostCard();
        }
      }
      scheduleHostStatus();
    }).catch(function () {
      state.hostStatusBusy = false;
      scheduleHostStatus();
    });
  }
  function scheduleHostStatus() {
    if (state.hostStatusTimer) { clearTimeout(state.hostStatusTimer); state.hostStatusTimer = null; }
    if (document.hidden) return;
    if (state.page === "dashboard" || state.page === "connect") {
      state.hostStatusTimer = setTimeout(pollHostStatus, 2000);
    }
  }
  function renderScanModal() {
    var modal = $("scan-modal");
    if (!modal || modal.hidden) return;
    var st = currentDiscoverList();
    var running = !!(state.discovering || st.running);
    var list = scanDeviceList();
    var hosts = setupHosts();
    var again = $("btn-scan-again");
    if (again) { again.disabled = running || state.hostsBusy; again.textContent = running ? "扫描中…" : "重新扫描"; }
    var status;
    if (running) {
      status = (st.found || []).length
        ? "已发现 " + (st.found || []).length + " 台设备 · 仍在扫描 / 监听 DHCP，可先添加…"
        : "正在扫描当前网络下的所有设备（ARP 约 2 秒；DHCP 模式再听 10 秒）…";
    } else if (st.error) {
      status = "扫描失败：" + st.error;
    } else if (st.done) {
      status = "扫描到 " + ((st.found || []).length) + " 台设备" + (st.scanned_at ? " · " + fmtTime(st.scanned_at) : "") +
        " · 已添加 " + hosts.length + " 台主机";
    } else {
      status = "准备扫描…";
    }
    var stEl = $("scan-status");
    stEl.textContent = status;
    stEl.className = "scan-status" + (st.error ? " bad" : "");
    var body = $("scan-body");
    body.innerHTML = "";
    if (!list.length) {
      var ph = document.createElement("div");
      ph.className = "scan-empty";
      if (running) ph.textContent = "正在扫描，请稍候…";
      else if (st.error) ph.textContent = "扫描失败，可点「重新扫描」重试。";
      else if (st.done) ph.textContent = "没有扫描到设备。确认 PC 与主机在同一局域网；主机重连 WiFi 后会自动出现在这里。";
      else ph.textContent = "点「重新扫描」开始。";
      body.appendChild(ph);
      return;
    }
    list.forEach(function (d) {
      var row = document.createElement("div");
      row.className = "scan-row" + (d.isHost ? " current" : "");
      var ipc = document.createElement("div");
      ipc.className = "scan-ip";
      var dot = document.createElement("span");
      dot.className = "scan-dot" + (d.online ? "" : (d.cached ? " cached" : " off"));
      ipc.appendChild(dot);
      var ipt = document.createElement("span");
      ipt.className = "mono";
      ipt.textContent = d.ip || "—";
      ipc.appendChild(ipt);
      if (d.isRouter) {
        var rg = document.createElement("span");
        rg.className = "scan-tag cached";
        rg.textContent = "路由器";
        ipc.appendChild(rg);
      } else if (d.console) {
        var tg = document.createElement("span");
        tg.className = "scan-tag";
        tg.textContent = d.vendor || "游戏主机";
        ipc.appendChild(tg);
      }
      if (d.cached) {
        var cg = document.createElement("span");
        cg.className = "scan-tag cached";
        cg.textContent = "缓存";
        ipc.appendChild(cg);
      } else if (!d.online) {
        var og = document.createElement("span");
        og.className = "scan-tag cached";
        og.textContent = "未在线";
        ipc.appendChild(og);
      }
      if (d.isHost) {
        var hg = document.createElement("span");
        hg.className = "scan-tag";
        hg.textContent = d.hostLabel;
        ipc.appendChild(hg);
        var ag = document.createElement("span");
        ag.className = "scan-tag cached";
        ag.textContent = "分配 " + (d.hostIp || "—");
        ipc.appendChild(ag);
      }
      row.appendChild(ipc);
      var mc = document.createElement("span");
      mc.className = "scan-mac mono";
      mc.textContent = d.mac;
      row.appendChild(mc);
      var pick = document.createElement("button");
      pick.type = "button";
      if (d.isRouter) {
        pick.className = "scan-pick na";
        pick.textContent = "路由器";
        pick.disabled = true;
        pick.title = "路由器不能添加为主机";
      } else if (d.isHost) {
        pick.className = "scan-pick added";
        pick.textContent = "取消";
        pick.title = "再点一下从主机列表移除";
        pick.disabled = !!state.hostsBusy;
        pick.addEventListener("click", function (ev) {
          ev.stopPropagation();
          removeHost(d.mac, d.hostLabel || d.vendor || "");
        });
      } else {
        pick.className = "scan-pick";
        pick.textContent = "添加";
        pick.title = "添加为一名主机并自动分配 IP";
        pick.disabled = !!state.hostsBusy;
        pick.addEventListener("click", function (ev) {
          ev.stopPropagation();
          addHost(d.mac, d.ip || "");
        });
      }
      row.appendChild(pick);
      body.appendChild(row);
    });
  }
  function renderDiscover() {
    var st = currentDiscoverList();
    var found = st.found || [];
    var manual = !!(state.setup && state.setup.network && state.setup.network.mode === "manual");
    var running = !!(state.discovering || st.running);
    var html = [];
    if (running) {
      html.push("<div class='step-note'>" + (manual
        ? "正在扫描当前网络下的所有设备（ARP，约 2–3 秒）…"
        : "正在扫描当前网络下的所有设备并监听 DHCP…（约 " + (st.seconds || 12) + " 秒；期间可让主机重连一次 WiFi）") + "</div>");
    } else if (st.error) {
      html.push("<div class='step-note'>发现失败：" + esc(st.error) + "</div>");
    } else if (st.done && !found.length) {
      html.push("<div class='step-note'>" + (manual
        ? "没有发现任何设备。确认 PC 与主机在同一局域网、主机已连上 WiFi，再点「发现主机」重试。"
        : "没有发现任何设备。确认 PC 与主机在同一个 WiFi / 局域网；主机重连一次 WiFi 后再点「发现主机」。") + "</div>");
    }
    var box = $("discover-list");
    if (box) {
      box.innerHTML = "";
      if (html.length) {
        var hint = document.createElement("div");
        hint.className = "step-note";
        hint.innerHTML = html[0];
        box.appendChild(hint);
      }
      scanDeviceList().forEach(function (item) {
        var row = document.createElement("div");
        row.className = "discover-row" + (item.isHost ? " current" : "");
        var vendor = document.createElement("span");
        vendor.className = "vendor";
        vendor.textContent = item.isRouter ? "路由器" : (item.vendor || "普通设备");
        if (!item.vendor && !item.isRouter) vendor.style.cssText = "color:var(--muted);border-color:var(--border)";
        row.appendChild(vendor);
        var mac = document.createElement("span");
        mac.className = "mac";
        mac.textContent = item.mac;
        row.appendChild(mac);
        var meta = document.createElement("span");
        meta.className = "meta";
        var src = item.source === "arp+dhcp" ? "" : "";
        meta.textContent = (item.ip ? item.ip + " · " : "") + (item.isHost ? ("主机 " + item.hostIp) : (item.isRouter ? "不可添加" : ""));
        row.appendChild(meta);
        if (item.isHost) {
          var cur = document.createElement("span");
          cur.className = "badge udp";
          cur.textContent = "已添加";
          row.appendChild(cur);
        }
        var sp = document.createElement("span");
        sp.className = "spacer";
        row.appendChild(sp);
        var btn = document.createElement("button");
        btn.className = "btn btn-outline btn-sm";
        if (item.isRouter) {
          btn.textContent = "路由器";
          btn.disabled = true;
        } else {
          btn.textContent = item.isHost ? "取消添加" : "添加主机";
          btn.disabled = !!state.hostsBusy;
          btn.addEventListener("click", function () {
            if (item.isHost) removeHost(item.mac, item.hostLabel || item.vendor || "");
            else addHost(item.mac, item.ip || "");
          });
        }
        row.appendChild(btn);
        box.appendChild(row);
      });
    }
    renderHosts();
    renderScanModal();
  }
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" })[c];
    });
  }

  function pollDiscover() {
    if (discoverTimer) return;
    discoverTimer = setTimeout(function () {
      discoverTimer = null;
      api("/api/discover").then(function (d) {
        state.discover = d;
        if (d.running) {
          state.discovering = true;
          renderDiscover();
          pollDiscover();
        } else {
          state.discovering = false;
          setDiscoverButtons(false);
          renderDiscover();
          if (state.setup) {
            state.setup.discover = d;
            renderSetup(state.setup);
          }
          if (d.error) toast("扫描主机失败：" + d.error, 4000);
        }
      }).catch(function () {
        state.discovering = false;
        setDiscoverButtons(false);
        pollDiscover();
      });
    }, 700);
  }

  function startDiscover() {
    if (state.discovering) return;
    state.discovering = true;
    var prev = (currentDiscoverList().found || []).slice();
    state.discover = { running: true, done: false, found: prev, seconds: 12, stage: "arp" };
    setDiscoverButtons(true);
    renderDiscover();
    toast("正在扫描当前网络下的所有设备…", 2400);
    api("/api/discover", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ seconds: 12 })
    }).then(function (d) {
      state.discover = d;
      renderDiscover();
      pollDiscover();
    }).catch(function (e) {
      state.discovering = false;
      setDiscoverButtons(false);
      toast("启动扫描失败：" + e, 4000);
      renderDiscover();
    });
  }

  function openScanModal() {
    var modal = $("scan-modal");
    if (!modal) return;
    modal.hidden = false;
    renderScanModal();
    if (!state.discovering && !(state.discover && state.discover.running)) {
      startDiscover();
    } else {
      pollDiscover();
    }
  }
  function closeScanModal() {
    var modal = $("scan-modal");
    if (modal) modal.hidden = true;
  }
  function applyHostsResult(res) {
    if (res.setup) {
      state.setup = res.setup;
      if (res.setup.discover) state.discover = res.setup.discover;
      renderSetup(res.setup);
      renderConnect();
    }
    renderDiscover();
    renderHosts();
    renderScanModal();
    pollStatus();
    pollHostStatus();
    loadNodes();
  }
  function addHost(mac, ipHint) {
    if (!mac || state.hostsBusy) return;
    state.hostsBusy = true;
    renderScanModal();
    api("/api/hosts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "add", mac: mac, ip: ipHint || "" })
    }).then(function (res) {
      state.hostsBusy = false;
      if (res.error) { toast("添加主机失败：" + res.error, 4500); loadSetup(true); renderScanModal(); return; }
      var a = res.added || {};
      var hl = "";
      ((res.setup && res.setup.hosts) || []).forEach(function (h) { if (normMac(h.mac) === normMac(a.mac)) hl = h.label || ""; });
      var ap = res.applied || {};
      var tail = ap.error ? ("；组件同步失败：" + ap.error) : (ap.pids ? "，中继 / 抢答已同步" : "");
      var oldNote = "";
      if (ipHint && a.ip && ipHint !== a.ip) {
        oldNote = "；它当前还拿着旧 IP " + ipHint + "，请在手机 WiFi 设置里「忘记此网络」再重连（只关开 WiFi 仍会先要旧 IP，抢不到）后换成 " + a.ip;
      }
      toast("已添加 " + (hl || "主机") + "（" + (a.ip || "—") + "）" + tail + oldNote, oldNote ? 5200 : 2800);
      applyHostsResult(res);
    }).catch(function (e) {
      state.hostsBusy = false;
      toast("添加主机失败：" + e, 4000);
      renderScanModal();
    });
  }
  function removeHost(mac, label) {
    if (!mac || state.hostsBusy) return;
    state.hostsBusy = true;
    renderScanModal();
    api("/api/hosts", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "remove", mac: mac })
    }).then(function (res) {
      state.hostsBusy = false;
      if (res.error) { toast("删除主机失败：" + res.error, 4500); loadSetup(true); renderScanModal(); return; }
      var ap = res.applied || {};
      if (ap.stopped) toast("已删除最后一台主机，加速已停止", 2800);
      else toast("已删除" + (label || "主机") + (ap.error ? "；组件同步失败：" + ap.error : ""), 2200);
      applyHostsResult(res);
    }).catch(function (e) {
      state.hostsBusy = false;
      toast("删除主机失败：" + e, 4000);
      renderScanModal();
    });
  }

  /* ---------------- subscription / core ---------------- */
  function importSub(payload, label) {
    if (state.subBusy) return;
    state.subBusy = true;
    $("btn-import-sub").disabled = true;
    $("btn-import-text").disabled = true;
    $("btn-import-verge").disabled = true;
    toast(label + "…", 3000);
    api("/api/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (res) {
      state.subBusy = false;
      $("btn-import-sub").disabled = false;
      $("btn-import-text").disabled = false;
      $("btn-import-verge").disabled = false;
      if (res.error) { toast("导入失败：" + res.error, 5000); return; }
      var s = res.setup || {};
      var sub = s.subscription || {};
      if (res.restart_error) toast("订阅已保存，但重启失败：" + res.restart_error, 5000);
      else toast("订阅已导入：" + (sub.proxies || 0) + " 个节点 / " + (sub.groups || 0) + " 个策略组" +
        (res.restarted ? "，已重启生效" : ""), 3500);
      state.showOnboarding = false;
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      state.subBusy = false;
      $("btn-import-sub").disabled = false;
      $("btn-import-text").disabled = false;
      $("btn-import-verge").disabled = false;
      toast("导入失败：" + e, 4000);
    });
  }

  $("btn-import-sub").addEventListener("click", function () {
    var url = ($("setup-sub-url").value || "").trim();
    if (!url) { toast("先粘贴订阅链接"); return; }
    importSub({ subscription: url, restart: true }, "正在下载并导入订阅");
  });
  $("setup-sub-url").addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); $("btn-import-sub").click(); } });
  $("btn-import-text").addEventListener("click", function () {
    var txt = ($("setup-sub-text").value || "").trim();
    if (!txt) { toast("先粘贴 Clash YAML 内容"); return; }
    importSub({ subscription_content: txt, restart: true }, "正在解析并导入订阅");
  });
  $("btn-import-verge").addEventListener("click", function () {
    importSub({ import_verge: true, restart: true }, "正在从 Clash Verge 导入订阅");
  });

  var coreTimer = null;
  function pollCore() {
    if (coreTimer) return;
    coreTimer = setTimeout(function () {
      coreTimer = null;
      api("/api/core").then(function (d) {
        var job = d.job || {};
        state.coreJob = job;
        if (job.running) {
          state.coreBusy = true;
          if (job.message && job.message !== state.coreMsg) {
            state.coreMsg = job.message;
            toast(job.message, 2400);
          }
          if (state.setup) renderSetup(state.setup);
          pollCore();
        } else {
          state.coreBusy = false;
          state.coreMsg = "";
          if (job.error) toast("内核下载失败：" + job.error, 6000);
          else toast("内核与 geodata 已就绪", 3000);
          loadSetup(true);
        }
      }).catch(function () {
        state.coreBusy = false;
        pollCore();
      });
    }, 1000);
  }
  function startCoreInstall() {
    if (state.coreBusy) return;
    state.coreBusy = true;
    state.coreMsg = "";
    state.coreJob = { running: true, message: "准备下载…" };
    $("btn-install-core").disabled = true;
    $("btn-install-core").textContent = "下载中…";
    toast("开始下载内核（约 60 MB）…", 3000);
    api("/api/core", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "install" })
    }).then(function (job) {
      state.coreJob = job;
      if (job.error) { state.coreBusy = false; toast("启动下载失败：" + job.error, 5000); loadSetup(true); return; }
      pollCore();
    }).catch(function (e) {
      state.coreBusy = false;
      toast("启动下载失败：" + e, 4000);
      loadSetup(true);
    });
  }
  $("btn-install-core").addEventListener("click", startCoreInstall);

  function startNpcapInstall(btnId) {
    btnId = btnId || "btn-install-npcap";
    var btn = $(btnId);
    var idleLabel = btnId === "btn-install-npcap" ? "一键下载并安装 Npcap" : "一键下载并安装";
    if (!btn || btn.disabled) return;
    btn.disabled = true;
    btn.textContent = "正在准备 Npcap 安装包…";
    toast("正在从 npcap.com 下载官方安装包…", 3000);
    api("/api/npcap", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "install" })
    }).then(function (res) {
      if (res && res.already) { toast("Npcap 已安装", 2500); loadSetup(true); return; }
      if (res && res.error) toast("启动失败：" + res.error, 5000);
      loadSetup(true);
    }).catch(function (e) {
      btn.disabled = false;
      btn.textContent = idleLabel;
      toast("启动失败：" + e, 4500);
    });
  }
  $("btn-install-npcap").addEventListener("click", function () { startNpcapInstall("btn-install-npcap"); });
  $("btn-install-npcap2").addEventListener("click", function () { startNpcapInstall("btn-install-npcap2"); });

  $("btn-discover").addEventListener("click", openScanModal);
  $("btn-discover-dash").addEventListener("click", openScanModal);
  $("scan-modal-close").addEventListener("click", closeScanModal);
  $("btn-scan-done").addEventListener("click", closeScanModal);
  $("scan-modal").addEventListener("click", function (ev) { if (ev.target === $("scan-modal")) closeScanModal(); });
  $("btn-scan-again").addEventListener("click", function () { if (!state.discovering) startDiscover(); });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && !$("scan-modal").hidden) closeScanModal();
  });
  function changeMode(mode) {
    if (state.modeBusy) return;
    var s = state.setup || {};
    var cur = (s.network && s.network.mode) || s.mode || "dhcp";
    if (mode === cur) return;
    // 乐观更新：先按新模式画卡片，不等后端（后端只切 DHCP 抢答，mihomo/relay 不动）
    state.modeBusy = true;
    state.pendingMode = mode;
    renderConnect();
    api("/api/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: mode, restart: true })
    }).then(function (res) {
      state.modeBusy = false;
      state.pendingMode = null;
      if (res.error) {
        toast("切换失败：" + res.error, 5000);
        renderConnect();
        loadSetup(true);
        return;
      }
      if (res.setup) {
        state.setup = res.setup;
        renderSetup(res.setup);
        renderSystem();
      }
      renderConnect();
      if (res.restart_error) toast("已保存，但应用失败：" + res.restart_error, 5000);
      else toast(mode === "manual" ? "已切换为手动 IP 模式" : "已切换为自动 DHCP 模式", 2200);
      pollStatus();
      loadNodes();
      loadSetup(true);
    }).catch(function (e) {
      state.modeBusy = false;
      state.pendingMode = null;
      toast("切换失败：" + e, 4000);
      renderConnect();
      loadSetup(true);
    });
  }
  $("btn-save-manual").addEventListener("click", function () {
    var ip = ($("m-console-ip").value || "").trim();
    var mask = ($("m-subnet-mask").value || "").trim();
    var dnsUp = ($("m-dns-upstream").value || "").trim();
    if (!ip || !mask) { toast("主机 IP 和子网掩码不能为空"); return; }
    var btn = $("btn-save-manual");
    btn.disabled = true;
    toast("正在保存手动 IP 设置…", 2200);
    api("/api/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ console_ip: ip, subnet_mask: mask, dns_upstream: dnsUp, restart: true })
    }).then(function (res) {
      btn.disabled = false;
      if (res.error) { toast("保存失败：" + res.error, 5000); return; }
      if (res.restart_error) toast("已保存，但应用失败：" + res.restart_error, 5000);
      else toast("手动 IP 设置已保存" + (res.restarted ? "，已重启" : ""), 2400);
      if (res.setup) { state.setup = res.setup; renderConnect(); renderSystem(); }
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      btn.disabled = false;
      toast("保存失败：" + e, 4000);
    });
  });
  $("btn-setup-refresh").addEventListener("click", function () { loadSetup(true); });
  $("btn-open-logs").addEventListener("click", function () { openTarget("logs"); });
  $("btn-open-data").addEventListener("click", function () { openTarget("data"); });
  $("btn-open-release").addEventListener("click", function () { openTarget("release"); });
  $("app-version").addEventListener("click", function () { openTarget("release"); });
  $("btn-setup-close").addEventListener("click", function () {
    state.showOnboarding = false;
    if (state.setup) renderSetup(state.setup);
  });
  $("btn-show-setup").addEventListener("click", function () {
    state.showOnboarding = true;
    location.hash = "#dashboard";
    loadSetup(true);
    window.scrollTo(0, 0);
    var main = document.querySelector(".main");
    if (main) main.scrollTop = 0;
  });
  $("setup-iface").addEventListener("change", function () {
    var name = $("setup-iface").value;
    if (!name) return;
    $("setup-iface").setAttribute("data-cur", name);
    api("/api/setup", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ interface: name, restart: true })
    }).then(function (res) {
      if (res.error) { toast("切换网卡失败：" + res.error, 4000); return; }
      toast("网卡已切换为 " + name + (res.restarted ? "，已重启加速" : ""), 2600);
      loadSetup(true);
      pollStatus();
    }).catch(function (e) { toast("切换网卡失败：" + e, 4000); });
  });

  /* ---------------- nodes ---------------- */
  function loadNodes() {
    api("/api/nodes").then(renderNodes).catch(function () {});
  }
  function natClass(verdict) {
    if (verdict === "cone") return "good";
    if (verdict === "symmetric") return "warn";
    if (verdict === "udp_blocked") return "bad";
    return "";
  }
  function renderNat(nat) {
    var box = $("nat-result");
    if (!nat) {
      box.hidden = true;
      box.innerHTML = "";
      box.className = "nat-result";
      return;
    }
    box.hidden = false;
    box.className = "nat-result " + natClass(nat.verdict);
    box.innerHTML = "";
    var head = document.createElement("div");
    head.className = "nat-head";
    var badge = document.createElement("span");
    badge.className = "badge" + (nat.verdict === "cone" ? " udp" : "");
    badge.textContent = nat.label || "NAT 测试";
    head.appendChild(badge);
    var who = document.createElement("span");
    who.className = "muted";
    who.textContent = (nat.node || "") + (nat.time ? " · " + nat.time : "") + (nat.elapsed_ms ? " · " + (nat.elapsed_ms / 1000).toFixed(1) + "s" : "");
    head.appendChild(who);
    box.appendChild(head);
    var detail = document.createElement("div");
    detail.className = "nat-detail";
    detail.textContent = nat.detail || "";
    box.appendChild(detail);
    if (nat.note) {
      var note = document.createElement("div");
      note.className = "nat-detail";
      note.textContent = nat.note;
      box.appendChild(note);
    }
  }
  function setNatBusy(busy) {
    state.natBusy = !!busy;
    var btn = $("btn-nat-test");
    if (!btn) return;
    btn.disabled = !!busy || !(state.nodes && !state.nodes.offline && (state.nodes.nodes || []).length);
    btn.textContent = busy ? "测试中…" : "测 NAT";
  }
  function runNatTest() {
    if (state.natBusy) return;
    if (!state.nodes || state.nodes.offline || !(state.nodes.nodes || []).length) {
      toast("先启动任务再测 NAT", 2400);
      return;
    }
    var forNode = state.nodes.now || "";
    setNatBusy(true);
    var box = $("nat-result");
    box.hidden = false;
    box.className = "nat-result";
    box.innerHTML = "<div class='nat-detail'>正在经当前出口向多个 STUN 服务器发探测（约 2–4 秒）…</div>";
    api("/api/nat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}"
    }).then(function (res) {
      if (state.nodes && state.nodes.offline) {
        state.natNode = ""; state.nat = null; setNatBusy(false); renderNat(null);
        return;
      }
      if (res && res.error) {
        state.nat = null;
        state.natNode = forNode || (state.nodes && state.nodes.now) || "";
        setNatBusy(false);
        box.hidden = false;
        box.className = "nat-result bad";
        box.innerHTML = "<div class='nat-detail'>NAT 测试失败：" + esc(res.error) + "</div>";
        return;
      }
      var cur = state.nodes && state.nodes.now || "";
      if (res.node && cur && res.node !== cur) {
        // 测试期间切了节点：丢弃旧结果，按新节点重新测
        state.nat = null; state.natNode = "";
        setNatBusy(false);
        renderNat(null);
        loadNodes();
        return;
      }
      state.nat = res;
      state.natNode = res.node || forNode || cur;
      setNatBusy(false);
      renderNat(res);
    }).catch(function (e) {
      state.nat = null;
      state.natNode = forNode || (state.nodes && state.nodes.now) || "";
      setNatBusy(false);
      box.hidden = false;
      box.className = "nat-result bad";
      box.innerHTML = "<div class='nat-detail'>NAT 测试失败：" + esc(e) + "</div>";
    });
  }
  function changeNode(name) {
    if (!name) return;
    var data = state.nodes || {};
    var current = data.offline ? (data.pinned || "") : (data.now || "");
    if (name === current && !data.error) return;
    state.nat = null;
    state.natNode = "";
    renderNat(null);
    if (nodePicker) nodePicker.btn.disabled = true;
    api("/api/node", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name })
    }).then(function (res) {
      if (res && res.error) { toast("切换失败：" + res.error, 4000); loadNodes(); return; }
      var offline = !!(res && res.offline);
      toast(offline ? ("已保存为出口：" + name + "（启动后生效）") : ("已切换到 " + name), 2200);
      loadNodes();
      pollStatus();
    }).catch(function (e) {
      toast("切换失败：" + e, 4000);
      loadNodes();
    });
  }
  function renderNodes(data) {
    state.nodes = data;
    var offline = !!data.offline;
    $("node-group-label").textContent = (data.group || "") + " · 当前 " + (data.now || "—") + (offline ? "（未启动）" : "");
    $("node-offline").hidden = !offline;
    if (offline) {
      $("node-offline-text").textContent = data.message || "加速任务未启动：下拉框里是本地订阅的节点，选好后再启动即可。";
    }
    var btn = $("btn-nat-test");
    var nodes = (data.nodes || []).slice().sort(function (a, b) {
      if (a.udp_friendly !== b.udp_friendly) return a.udp_friendly ? -1 : 1;
      return (a.delay || 9999) - (b.delay || 9999);
    });
    if (data.error) {
      if (nodePicker) nodePicker.set([], "", { disabled: true, placeholder: "节点信息暂时不可用" });
      $("node-meta").textContent = "节点信息暂时不可用：" + data.error + "（稍后自动重试）";
      btn.disabled = true;
      if (!state.natBusy) renderNat(null);
      return;
    }
    var selected = data.now || data.pinned || "";
    var udpOpts = [], otherOpts = [];
    nodes.forEach(function (n) {
      var o = {
        value: n.name, name: n.name, protocol: n.protocol || "", udp: !!n.udp_friendly,
        sub: offline ? "未测速" : (n.delay ? n.delay + " ms" : ""),
        btnHtml: "<span class='opt-name'>" + esc(n.name) + "</span>" +
          (n.protocol ? "<span class='badge'>" + esc(n.protocol) + "</span>" : "") +
          (n.udp_friendly ? "<span class='badge udp'>UDP 友好</span>" : "")
      };
      if (n.udp_friendly) udpOpts.push(o); else otherOpts.push(o);
    });
    var groups = [];
    var hasSelected = nodes.some(function (n) { return n.name === selected; });
    if (selected && !hasSelected) {
      groups.push({ label: "已固定（当前订阅里没有）", options: [{
        value: selected, name: selected, sub: "当前订阅里没有这个节点，请重新选择",
        btnHtml: "<span class='opt-name'>" + esc(selected) + "</span><span class='badge'>不在订阅里</span>"
      }] });
    }
    groups.push({ label: "UDP 友好（预计 NAT A/B）", options: udpOpts });
    groups.push({ label: "其他节点（UDP 可能受限）", options: otherOpts });
    if (nodePicker) {
      nodePicker.set(groups, selected, { disabled: !nodes.length, placeholder: offline ? (selected || "未选择") : "（没有可用节点）" });
    }
    var cur = null;
    for (var i = 0; i < nodes.length; i++) {
      if (nodes[i].name === selected) { cur = nodes[i]; break; }
    }
    var metaHtml = "";
    if (cur) {
      metaHtml = esc((offline ? "已保存：" : "当前：") + cur.name) + " · " + esc(cur.protocol || "?") +
        (cur.udp_friendly ? " <span class=\"badge udp\">UDP 友好</span>" : "") +
        " · " + esc(cur.delay ? cur.delay + " ms" : (offline ? "未测速" : "延迟未知"));
    } else if (selected) {
      metaHtml = "已固定：" + esc(selected) + "（当前订阅里没有这个节点，请重新选择）";
    } else if (nodes.length) {
      metaHtml = "尚未选择出口节点（跟随自动选择）";
    } else {
      metaHtml = esc(data.message || "暂无节点");
    }
    $("node-meta").innerHTML = metaHtml;
    btn.disabled = offline || !nodes.length || !!state.natBusy;
    btn.textContent = state.natBusy ? "测试中…" : "测 NAT";
    btn.title = offline ? "先启动任务，再测 NAT" : "";
    if (offline) {
      state.natNode = "";
      state.nat = null;
      if (!state.natBusy) renderNat(null);
    } else if (!state.natBusy && nodes.length && data.now && state.natNode !== data.now) {
      // 每次进入页面 / 切换节点 / 启动任务：自动重新测一次 NAT
      var key = data.now;
      state.natNode = key;
      state.nat = null;
      renderNat(null);
      setTimeout(function () {
        if (state.nodes && !state.nodes.offline && (state.nodes.now || "") === key) runNatTest();
      }, 200);
    }
  }
  $("btn-node-start").addEventListener("click", function () {
    act("start", "启动中");
    setTimeout(loadNodes, 5000);
    setTimeout(loadNodes, 8000);
  });
  $("btn-nat-test").addEventListener("click", runNatTest);

  /* ---------------- subscriptions (Clash Verge style) ---------------- */
  function fmtAgo(ts) {
    ts = Number(ts) || 0;
    if (!ts) return "—";
    var sec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (sec < 60) return "刚刚";
    if (sec < 3600) return Math.floor(sec / 60) + " 分钟前";
    if (sec < 86400) return Math.floor(sec / 3600) + " 小时前";
    return Math.floor(sec / 86400) + " 天前";
  }
  function loadSubs() {
    return api("/api/subscriptions").then(renderSubs).catch(function () {});
  }
  function subItem(id) {
    var items = (state.subs && state.subs.items) || [];
    for (var i = 0; i < items.length; i++) if (items[i].id === id) return items[i];
    return null;
  }
  function subUsageHtml(it) {
    var usage = it.usage || null;
    var used = usage ? (Number(usage.upload) || 0) + (Number(usage.download) || 0) : 0;
    var total = usage ? Number(usage.total) || 0 : 0;
    var pct = total > 0 ? Math.max(0, Math.min(100, used / total * 100)) : 0;
    if (usage && total > 0) {
      return "<div class='sub-usage'><div class='sub-usage-text'><span class='used'>" + esc(fmtBytes(used)) +
        "</span><span>/ " + esc(fmtBytes(total)) + "</span></div><div class='sub-bar'><div class='sub-bar-fill' style='width:" +
        pct.toFixed(1) + "%'></div></div></div>";
    }
    return "<div class='sub-usage'><div class='sub-usage-text'><span>用量信息</span><span>" +
      (it.kind === "paste" ? "粘贴导入" : it.kind === "file" ? "本地 YAML" : "订阅未提供") + "</span></div></div>";
  }
  function buildSubCard(id) {
    var card = document.createElement("div");
    card.className = "sub-card";
    card.setAttribute("data-id", id);
    card.setAttribute("title", "点击切换为当前订阅 · 右键更多操作");
    card.innerHTML =
      "<div class='sub-head'>" +
        "<span class='sub-ico'><svg viewBox='0 0 24 24'><rect x='4' y='5' width='16' height='5' rx='1'/><rect x='4' y='14' width='16' height='5' rx='1'/></svg></span>" +
        "<span class='sub-name'></span>" +
        "<span class='sub-now' hidden>当前</span>" +
        "<button type='button' class='sub-refresh' title='刷新订阅'><svg viewBox='0 0 24 24'><path d='M20 11a8 8 0 1 0-2.3 6.3M20 4v7h-7'/></svg></button>" +
      "</div>" +
      "<div class='sub-row'><span class='sub-host'></span><span class='sub-time'></span></div>" +
      "<div class='sub-usage'></div>" +
      "<div class='sub-foot'><span class='sub-meta'></span><button type='button' class='sub-del' title='删除订阅'>删除</button></div>";
    card._ui = {
      name: card.querySelector(".sub-name"),
      now: card.querySelector(".sub-now"),
      refresh: card.querySelector(".sub-refresh"),
      host: card.querySelector(".sub-host"),
      time: card.querySelector(".sub-time"),
      usage: card.querySelector(".sub-usage"),
      meta: card.querySelector(".sub-meta"),
      del: card.querySelector(".sub-del")
    };
    // 事件里按 id 现查最新数据：卡片节点会被复用，闭包里的旧 name/active 不能用
    card.addEventListener("click", function () {
      var cur = subItem(id);
      activateSub(id, cur ? cur.name : "", !!(cur && cur.active));
    });
    card.addEventListener("contextmenu", function (ev) {
      ev.preventDefault();
      ev.stopPropagation();
      var cur = subItem(id);
      if (cur) openSubCtx(ev.clientX, ev.clientY, cur);
    });
    card._ui.refresh.addEventListener("click", function (ev) {
      ev.stopPropagation();
      var cur = subItem(id);
      refreshSub(id, !!(cur && cur.active), card._ui.refresh);
    });
    bindSubDelete(card._ui.del, id);
    return card;
  }
  function updateSubCard(card, it) {
    var ui = card._ui;
    if (!ui) return;
    var active = !!it.active;
    if (card.classList.contains("active") !== active) card.classList.toggle("active", active);
    if (ui.name.textContent !== (it.name || "未命名订阅")) ui.name.textContent = it.name || "未命名订阅";
    if (ui.now.hidden !== !active) ui.now.hidden = !active;
    var host = it.host || it.source_label || "—";
    if (ui.host.textContent !== host) ui.host.textContent = host;
    var ago = fmtAgo(it.updated_ts);
    if (ui.time.textContent !== ago) ui.time.textContent = ago;
    var usageHtml = subUsageHtml(it);
    if (ui.usage._html !== usageHtml) { ui.usage.innerHTML = usageHtml; ui.usage._html = usageHtml; }
    var meta = (it.proxies || 0) + " 节点 · " + (it.rules || 0) + " 规则";
    if (ui.meta.textContent !== meta) ui.meta.textContent = meta;
  }
  // 原位更新（按 data-id 复用卡片 DOM）：切换订阅只改 class/文字，不重建整张网格 ——
  // 之前 grid.innerHTML="" 全量重建两次（乐观一次 + 服务端一次），卡片会闪、圆角兜底也会重扫一遍。
  function renderSubs(data) {
    state.subs = data || { active: "", items: [] };
    var grid = $("sub-grid");
    var items = state.subs.items || [];
    $("sub-empty").hidden = items.length > 0;
    var existing = {};
    Array.prototype.forEach.call(grid.children, function (c) {
      var cid = c.getAttribute("data-id");
      if (cid) existing[cid] = c;
    });
    var keep = {};
    items.forEach(function (it, idx) {
      keep[it.id] = true;
      var card = existing[it.id] || buildSubCard(it.id);
      updateSubCard(card, it);
      var at = grid.children[idx];
      if (at !== card) grid.insertBefore(card, at || null);
    });
    Array.prototype.slice.call(grid.children).forEach(function (c) {
      var cid = c.getAttribute("data-id");
      if (!keep[cid]) grid.removeChild(c);
    });
  }
  function activateSub(id, name, alreadyActive) {
    if (alreadyActive || state.subsBusy) return;
    if (!state.subs || state.subs.active === id) return;
    state.subsBusy = true;
    var prev = state.subs;
    var optimistic = { active: id, items: (prev.items || []).map(function (it) {
      return { id: it.id, name: it.name, host: it.host, kind: it.kind, source_label: it.source_label,
        updated_at: it.updated_at, updated_ts: it.updated_ts, proxies: it.proxies, groups: it.groups,
        rules: it.rules, bytes: it.bytes, usage: it.usage, active: it.id === id };
    }) };
    renderSubs(optimistic);
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "activate", id: id })
    }).then(function (res) {
      state.subsBusy = false;
      if (res.error) { toast("切换失败：" + res.error, 4500); renderSubs(prev); loadSubs(); return; }
      var ap = res.applied || {};
      var how = ap.reloaded ? "（内核已热重载）" : (ap.restarted ? "（已重启组件）" : (ap.error ? "（生效失败：" + ap.error + "）" : ""));
      toast("已切换为当前订阅：" + (name || "") + how, 2400);
      state.subs = res;
      renderSubs(res);
      state.natNode = "";
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      state.subsBusy = false;
      toast("切换失败：" + e, 4000);
      renderSubs(prev);
      loadSubs();
    });
  }
  function refreshSub(id, active, btn, viaProxy) {
    if (state.subsBusy) return;
    state.subsBusy = true;
    if (btn) { btn.classList.add("spin"); btn.disabled = true; }
    if (viaProxy) toast("正在经当前出口节点走代理更新订阅…", 2200);
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "refresh", id: id, proxy: !!viaProxy })
    }).then(function (res) {
      state.subsBusy = false;
      if (btn) { btn.classList.remove("spin"); btn.disabled = false; }
      if (res.error) { toast("刷新失败：" + res.error, 4500); loadSubs(); return; }
      var ap = res.applied || {};
      var how = viaProxy ? "（走代理）" : "";
      toast(active ? ("已刷新当前订阅" + how + (ap.reloaded ? "并热重载内核" : ap.restarted ? "并重启组件" : "")) : ("订阅已刷新" + how), 2200);
      state.subs = res;
      renderSubs(res);
      if (active) {
        state.natNode = "";
        loadSetup(true);
        pollStatus();
        loadNodes();
      }
    }).catch(function (e) {
      state.subsBusy = false;
      if (btn) { btn.classList.remove("spin"); btn.disabled = false; }
      toast("刷新失败：" + e, 4000);
      loadSubs();
    });
  }
  function deleteSub(id, name, active) {
    if (state.subsBusy) return;
    state.subsBusy = true;
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "delete", id: id })
    }).then(function (res) {
      state.subsBusy = false;
      if (res.error) { toast("删除失败：" + res.error, 4500); loadSubs(); return; }
      var ap = res.applied || {};
      toast("已删除订阅：" + (name || "") + (active ? (ap.reloaded ? "，已切换内核配置" : ap.restarted ? "，已切换并重启" : "") : ""), 2400);
      state.subs = res;
      renderSubs(res);
      state.natNode = "";
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      state.subsBusy = false;
      toast("删除失败：" + e, 4000);
      loadSubs();
    });
  }
  function bindSubDelete(btn, id) {
    var armed = false, timer = null;
    btn.addEventListener("click", function (ev) {
      ev.stopPropagation();
      if (state.subsBusy) return;
      if (!armed) {
        armed = true;
        btn.classList.add("danger");
        btn.textContent = "确认删除";
        timer = setTimeout(function () { armed = false; btn.classList.remove("danger"); btn.textContent = "删除"; }, 2800);
        return;
      }
      clearTimeout(timer);
      var cur = subItem(id) || {};
      btn.disabled = true;
      deleteSub(id, cur.name || "", !!cur.active);
    });
  }
  function importSubUrl() {
    if (state.subsBusy) return;
    var input = $("sub-url");
    var url = (input.value || "").trim();
    if (!url) { toast("先粘贴订阅链接", 2200); input.focus(); return; }
    state.subsBusy = true;
    var btn = $("btn-sub-import");
    btn.disabled = true;
    btn.textContent = "导入中…";
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "import_url", url: url })
    }).then(function (res) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "导入";
      if (res.error) { toast("导入失败：" + res.error, 5000); return; }
      input.value = "";
      var ap = res.applied || {};
      toast("已导入订阅" + (ap.reloaded ? "并热重载内核" : ap.restarted ? "并重启组件" : ""), 2400);
      state.subs = res;
      renderSubs(res);
      state.natNode = "";
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "导入";
      toast("导入失败：" + e, 4000);
    });
  }
  function openSubModal() {
    $("sub-form-err").hidden = true;
    $("sub-modal").hidden = false;
    setTimeout(function () { var f = $("sub-form-url"); if (f) f.focus(); }, 60);
  }
  function closeSubModal() {
    $("sub-modal").hidden = true;
  }
  function addSubFromModal() {
    if (state.subsBusy) return;
    var name = ($("sub-form-name").value || "").trim();
    var url = ($("sub-form-url").value || "").trim();
    var file = ($("sub-form-file").value || "").trim();
    var content = $("sub-form-content").value || "";
    var err = $("sub-form-err");
    if (!url && !file && !content.trim()) {
      err.textContent = "请至少填写订阅链接、本地 YAML 路径、粘贴 YAML 中的一种。";
      err.hidden = false;
      return;
    }
    err.hidden = true;
    var payload = { action: "add", name: name };
    if (url) payload.url = url;
    else if (file) payload.file = file;
    else payload.content = content;
    state.subsBusy = true;
    var btn = $("btn-sub-add");
    btn.disabled = true;
    btn.textContent = "添加中…";
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    }).then(function (res) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "添加";
      if (res.error) {
        err.textContent = res.error;
        err.hidden = false;
        return;
      }
      closeSubModal();
      $("sub-form-name").value = "";
      $("sub-form-url").value = "";
      $("sub-form-file").value = "";
      $("sub-form-content").value = "";
      var ap = res.applied || {};
      toast("已添加订阅" + (ap.reloaded ? "并热重载内核" : ap.restarted ? "并重启组件" : ""), 2400);
      state.subs = res;
      renderSubs(res);
      state.natNode = "";
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "添加";
      err.textContent = "添加失败：" + e;
      err.hidden = false;
    });
  }
  function importVergeAll() {
    if (state.subsBusy) return;
    state.subsBusy = true;
    var top = $("btn-sub-verge");
    var mbtn = $("btn-sub-form-verge");
    if (top) { top.disabled = true; top.textContent = "导入中…"; }
    if (mbtn) mbtn.disabled = true;
    toast("正在读取 Clash Verge 的订阅并下载…", 2400);
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "import_verge" })
    }).then(function (res) {
      state.subsBusy = false;
      if (top) { top.disabled = false; top.textContent = "从 Clash Verge 导入全部"; }
      if (mbtn) mbtn.disabled = false;
      if (res.error) { toast("导入失败：" + res.error, 5000); return; }
      var n = res.imported != null ? res.imported : 0;
      var skip = res.skipped || [];
      toast("已从 Clash Verge 导入 " + n + " 个订阅" + (skip.length ? "，" + skip.length + " 个失败" : ""), 3200);
      closeSubModal();
      state.subs = res;
      renderSubs(res);
      state.natNode = "";
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      state.subsBusy = false;
      if (top) { top.disabled = false; top.textContent = "从 Clash Verge 导入全部"; }
      if (mbtn) mbtn.disabled = false;
      toast("导入失败：" + e, 4000);
    });
  }
  $("btn-sub-import").addEventListener("click", importSubUrl);
  $("sub-url").addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); importSubUrl(); } });
  $("btn-sub-new").addEventListener("click", openSubModal);
  $("btn-sub-verge").addEventListener("click", importVergeAll);
  $("btn-sub-form-verge").addEventListener("click", importVergeAll);
  $("btn-sub-add").addEventListener("click", addSubFromModal);
  $("btn-sub-cancel").addEventListener("click", closeSubModal);
  $("sub-modal-close").addEventListener("click", closeSubModal);
  $("sub-modal").addEventListener("click", function (ev) { if (ev.target === $("sub-modal")) closeSubModal(); });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && !$("sub-modal").hidden) closeSubModal();
  });

  /* ---------------- subscription context menu & dialogs ---------------- */
  function closeSubCtx() {
    var m = $("sub-ctx");
    if (!m || m.hidden) return;
    m.hidden = true;
    m.innerHTML = "";
    state.ctxItem = null;
  }
  function openSubCtx(x, y, item) {
    closeSubCtx();
    state.ctxItem = item;
    var running = !!(state.status && state.status.running);
    var canHome = !!(item.home_url && /^https?:\/\//.test(item.home_url));
    var canShare = item.kind === "url";
    var rows = [
      { act: "home", label: "首页", disabled: !canHome, title: canHome ? "打开订阅主页" : "该订阅没有主页地址（先刷新一次订阅）" },
      { act: "use", label: "使用" },
      { act: "qr", label: "分享二维码", disabled: !canShare, title: canShare ? "生成订阅链接二维码" : "本地 / 粘贴导入的订阅没有可分享链接" },
      { sep: true },
      { act: "info", label: "编辑信息" },
      { act: "file", label: "编辑文件" },
      { act: "rules", label: "编辑规则" },
      { act: "nodes", label: "编辑节点" },
      { act: "groups", label: "编辑代理组" },
      { act: "overwrite", label: "扩展覆写配置", disabled: true, title: "Clash Verge 的全局覆写功能，本程序暂未支持", tag: "未支持" },
      { act: "script", label: "扩展脚本", disabled: true, title: "Clash Verge 的脚本功能，本程序暂未支持", tag: "未支持" },
      { act: "openfile", label: "打开文件" },
      { sep: true },
      { act: "update", label: "更新" },
      { act: "update_proxy", label: "更新（代理）", disabled: !running, title: running ? "经当前出口节点走代理下载订阅" : "先启动任务，才能走代理更新" },
      { sep: true },
      { act: "delete", label: "删除", danger: true }
    ];
    var menu = $("sub-ctx");
    menu.innerHTML = "";
    rows.forEach(function (row) {
      if (row.sep) {
        var sp = document.createElement("div");
        sp.className = "ctx-sep";
        menu.appendChild(sp);
        return;
      }
      var b = document.createElement("button");
      b.type = "button";
      b.className = "ctx-item" + (row.danger ? " danger" : "");
      b.setAttribute("data-act", row.act);
      b.disabled = !!row.disabled;
      if (row.title) b.title = row.title;
      b.innerHTML = "<span>" + esc(row.label) + "</span>" + (row.tag ? "<span class='ctx-tag'>" + esc(row.tag) + "</span>" : "");
      if (!row.disabled) {
        b.addEventListener("click", function (ev) {
          ev.stopPropagation();
          closeSubCtx();
          handleSubCtx(row.act, item);
        });
      }
      menu.appendChild(b);
    });
    menu.hidden = false;
    menu.style.left = "0px";
    menu.style.top = "0px";
    var w = menu.offsetWidth, h = menu.offsetHeight;
    var left = Math.min(Math.max(6, x), Math.max(6, window.innerWidth - w - 8));
    var top = Math.min(Math.max(6, y), Math.max(6, window.innerHeight - h - 8));
    menu.style.left = left + "px";
    menu.style.top = top + "px";
  }
  function handleSubCtx(act, item) {
    if (act === "home") {
      subActionOpen(item.id, "home");
    } else if (act === "use") {
      if (item.active) toast("已经是当前订阅", 1600);
      else activateSub(item.id, item.name, false);
    } else if (act === "qr") {
      openQr(item);
    } else if (act === "info") {
      openInfo(item);
    } else if (act === "file") {
      openFileEditor(item, "");
    } else if (act === "rules") {
      openFileEditor(item, "rules");
    } else if (act === "nodes") {
      openFileEditor(item, "proxies");
    } else if (act === "groups") {
      openFileEditor(item, "proxy-groups");
    } else if (act === "openfile") {
      subActionOpen(item.id, "file");
    } else if (act === "update") {
      refreshSub(item.id, !!item.active, null, false);
    } else if (act === "update_proxy") {
      refreshSub(item.id, !!item.active, null, true);
    } else if (act === "delete") {
      openDel(item);
    }
  }
  function subActionOpen(id, what) {
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "open", id: id, what: what })
    }).then(function (res) {
      if (res.error) { toast("打开失败：" + res.error, 4000); return; }
      toast(what === "home" ? "已打开订阅主页" : "已用系统默认程序打开订阅文件", 2200);
    }).catch(function (e) { toast("打开失败：" + e, 4000); });
  }
  function copyText(text) {
    return new Promise(function (resolve, reject) {
      function fallback() {
        try {
          var ta = document.createElement("textarea");
          ta.value = text;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.focus();
          ta.select();
          var ok = document.execCommand("copy");
          ta.remove();
          if (ok) resolve(); else reject(new Error("复制失败"));
        } catch (e) { reject(e); }
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(resolve).catch(fallback);
      } else {
        fallback();
      }
    });
  }
  function openQr(item) {
    state.shareUrl = "";
    $("qr-name").textContent = item.name || "";
    $("qr-host").textContent = item.host || "";
    $("qr-box").innerHTML = "<div class='muted'>生成中…</div>";
    $("qr-modal").hidden = false;
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "share", id: item.id })
    }).then(function (res) {
      if (res.error) {
        $("qr-box").innerHTML = "<div class='muted'>" + esc(res.error) + "</div>";
        return;
      }
      state.shareUrl = res.url || "";
      try {
        var qr = qrcode(0, "M");
        qr.addData(state.shareUrl);
        qr.make();
        $("qr-box").innerHTML = qr.createSvgTag({ cellSize: 4, margin: 3, scalable: true, alt: "订阅二维码" });
      } catch (e) {
        $("qr-box").innerHTML = "<div class='muted'>二维码生成失败：" + esc(e) + "</div>";
      }
    }).catch(function (e) {
      $("qr-box").innerHTML = "<div class='muted'>" + esc(e) + "</div>";
    });
  }
  function openInfo(item) {
    state.editItem = item;
    $("info-name").value = item.name || "";
    $("info-home").value = item.home_url || "";
    $("info-err").hidden = true;
    $("info-modal").hidden = false;
    setTimeout(function () { $("info-name").focus(); }, 60);
  }
  function saveInfo() {
    if (!state.editItem || state.subsBusy) return;
    var name = ($("info-name").value || "").trim();
    var home = ($("info-home").value || "").trim();
    var err = $("info-err");
    if (!name) { err.textContent = "名称不能为空"; err.hidden = false; return; }
    if (home && !/^https?:\/\//.test(home)) { err.textContent = "首页地址需要 http:// 或 https:// 开头（或留空）"; err.hidden = false; return; }
    err.hidden = true;
    state.subsBusy = true;
    var btn = $("btn-info-save");
    btn.disabled = true;
    btn.textContent = "保存中…";
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "edit_info", id: state.editItem.id, name: name, home_url: home })
    }).then(function (res) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "保存";
      if (res.error) { err.textContent = res.error; err.hidden = false; return; }
      $("info-modal").hidden = true;
      toast("订阅信息已更新", 2200);
      state.subs = res;
      renderSubs(res);
      loadSetup(true);
    }).catch(function (e) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "保存";
      err.textContent = "保存失败：" + e;
      err.hidden = false;
    });
  }
  var FILE_TITLES = { "": "编辑文件", rules: "编辑规则", proxies: "编辑节点", "proxy-groups": "编辑代理组" };
  var FILE_HINTS = {
    "": "编辑整份订阅 YAML；保存时会按 Clash 订阅规则校验，当前订阅会立即热重载内核。",
    rules: "已定位到 rules 段落（规则）；保存会校验整份 YAML，当前订阅会热重载内核。",
    proxies: "已定位到 proxies 段落（节点）；保存会校验整份 YAML，当前订阅会热重载内核。",
    "proxy-groups": "已定位到 proxy-groups 段落（代理组）；保存会校验整份 YAML，当前订阅会热重载内核。"
  };
  function openFileEditor(item, section) {
    state.editItem = item;
    state.editSection = section || "";
    $("file-modal-title").textContent = FILE_TITLES[state.editSection] || "编辑文件";
    $("file-modal-hint").textContent = FILE_HINTS[state.editSection] || FILE_HINTS[""];
    $("file-err").hidden = true;
    $("file-meta").textContent = "读取中…";
    $("file-text").value = "";
    $("file-text").disabled = true;
    $("btn-file-save").disabled = true;
    $("file-modal").hidden = false;
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "read_file", id: item.id })
    }).then(function (res) {
      if (res.error) {
        $("file-meta").textContent = "";
        $("file-err").textContent = res.error;
        $("file-err").hidden = false;
        return;
      }
      var ta = $("file-text");
      ta.disabled = false;
      ta.value = res.text || "";
      $("btn-file-save").disabled = false;
      var lines = ta.value.split("\n");
      $("file-meta").textContent = (item.name || "") + " · " + lines.length + " 行";
      var idx = -1;
      if (state.editSection) {
        for (var li = 0; li < lines.length; li++) {
          if (lines[li].replace(/\s+$/, "") === state.editSection + ":") {
            var prefix = lines.slice(0, li).join("\n");
            idx = prefix.length + (li ? 1 : 0);
            break;
          }
        }
        if (idx < 0) {
          $("file-modal-hint").textContent = FILE_HINTS[state.editSection] + "（没找到该段落，可手动编辑整份文件）";
        }
      }
      ta.focus();
      if (idx >= 0) {
        var lineNo = ta.value.slice(0, idx).split("\n").length - 1;
        ta.setSelectionRange(idx, idx);
        ta.scrollTop = Math.max(0, lineNo * 18 - 60);
      }
    }).catch(function (e) {
      $("file-meta").textContent = "";
      $("file-err").textContent = "读取失败：" + e;
      $("file-err").hidden = false;
    });
  }
  function saveFileEditor() {
    if (!state.editItem || state.subsBusy) return;
    var text = $("file-text").value || "";
    var err = $("file-err");
    err.hidden = true;
    if (!text.trim()) { err.textContent = "内容不能为空"; err.hidden = false; return; }
    state.subsBusy = true;
    var btn = $("btn-file-save");
    btn.disabled = true;
    btn.textContent = "校验并保存…";
    api("/api/subscriptions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "save_file", id: state.editItem.id, text: text })
    }).then(function (res) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "保存并生效";
      if (res.error) { err.textContent = res.error; err.hidden = false; return; }
      $("file-modal").hidden = true;
      var ap = res.applied || {};
      toast("已保存" + (ap.reloaded ? "，内核已热重载" : ap.restarted ? "，已重启组件" : (ap.error ? "，但生效失败：" + ap.error : "")), 2600);
      state.subs = res;
      renderSubs(res);
      state.natNode = "";
      loadSetup(true);
      pollStatus();
      loadNodes();
    }).catch(function (e) {
      state.subsBusy = false;
      btn.disabled = false;
      btn.textContent = "保存并生效";
      err.textContent = "保存失败：" + e;
      err.hidden = false;
    });
  }
  function openDel(item) {
    state.delPending = item;
    $("del-name").textContent = item.name || "";
    $("del-modal").hidden = false;
  }
  function confirmDel() {
    if (!state.delPending || state.subsBusy) return;
    var item = state.delPending;
    state.delPending = null;
    $("del-modal").hidden = true;
    deleteSub(item.id, item.name, !!item.active);
  }
  $("btn-qr-copy").addEventListener("click", function () {
    if (!state.shareUrl) { toast("还没拿到订阅链接", 1800); return; }
    copyText(state.shareUrl).then(function () { toast("已复制订阅链接（含 token，别外传）", 2400); })
      .catch(function (e) { toast("复制失败：" + e, 2600); });
  });
  $("qr-modal-close").addEventListener("click", function () { $("qr-modal").hidden = true; });
  $("qr-modal").addEventListener("click", function (ev) { if (ev.target === $("qr-modal")) $("qr-modal").hidden = true; });
  $("info-modal-close").addEventListener("click", function () { $("info-modal").hidden = true; });
  $("btn-info-cancel").addEventListener("click", function () { $("info-modal").hidden = true; });
  $("info-modal").addEventListener("click", function (ev) { if (ev.target === $("info-modal")) $("info-modal").hidden = true; });
  $("btn-info-save").addEventListener("click", saveInfo);
  $("file-modal-close").addEventListener("click", function () { $("file-modal").hidden = true; });
  $("btn-file-cancel").addEventListener("click", function () { $("file-modal").hidden = true; });
  $("btn-file-save").addEventListener("click", saveFileEditor);
  $("del-modal-close").addEventListener("click", function () { state.delPending = null; $("del-modal").hidden = true; });
  $("btn-del-cancel").addEventListener("click", function () { state.delPending = null; $("del-modal").hidden = true; });
  $("del-modal").addEventListener("click", function (ev) { if (ev.target === $("del-modal")) { state.delPending = null; $("del-modal").hidden = true; } });
  $("btn-del-confirm").addEventListener("click", confirmDel);
  document.addEventListener("click", function (ev) {
    if (!$("sub-ctx").hidden && !$("sub-ctx").contains(ev.target)) closeSubCtx();
  });
  document.addEventListener("contextmenu", function (ev) {
    if (!$("sub-ctx").hidden && !$("sub-ctx").contains(ev.target)) closeSubCtx();
  });
  window.addEventListener("scroll", function () { if (!$("sub-ctx").hidden) closeSubCtx(); }, true);
  window.addEventListener("resize", function () { if (!$("sub-ctx").hidden) closeSubCtx(); });
  document.addEventListener("keydown", function (ev) {
    if (ev.key !== "Escape") return;
    if (!$("confirm-modal").hidden) { closeConfirm(false); return; }
    if (!$("sub-ctx").hidden) { closeSubCtx(); return; }
    if (!$("qr-modal").hidden) { $("qr-modal").hidden = true; return; }
    if (!$("del-modal").hidden) { state.delPending = null; $("del-modal").hidden = true; return; }
    if (!$("info-modal").hidden && !state.subsBusy) { $("info-modal").hidden = true; return; }
    if (!$("file-modal").hidden && !state.subsBusy) { $("file-modal").hidden = true; return; }
  });

  /* ---------------- confirm modal ---------------- */
  var confirmPending = null;
  function confirmAction(title, text, okLabel, opts) {
    opts = opts || {};
    return new Promise(function (resolve) {
      confirmPending = resolve;
      $("confirm-title").textContent = title || "确认";
      $("confirm-text").textContent = text || "";
      var ok = $("confirm-ok");
      ok.textContent = okLabel || "确定";
      ok.className = "btn btn-sm " + (opts.danger ? "btn-danger" : "btn-primary");
      $("confirm-modal").hidden = false;
      try { $("confirm-cancel").focus(); } catch (e) {}
    });
  }
  function closeConfirm(ok) {
    var resolve = confirmPending;
    confirmPending = null;
    $("confirm-modal").hidden = true;
    if (resolve) resolve(!!ok);
  }
  $("confirm-ok").addEventListener("click", function () { closeConfirm(true); });
  $("confirm-cancel").addEventListener("click", function () { closeConfirm(false); });
  $("confirm-close").addEventListener("click", function () { closeConfirm(false); });
  $("confirm-modal").addEventListener("click", function (ev) { if (ev.target === $("confirm-modal")) closeConfirm(false); });

  /* ---------------- logs ---------------- */
  var logForceBottom = true;   // 刚进页面 / 切标签时滚到底；平时只在你本来就贴着底部时才跟随
  function loadLogs() {
    api("/api/logs?name=" + state.logName + "&lines=200").then(function (data) {
      var box = $("logbox");
      var lines = data.lines || [];
      var atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 32;
      box.textContent = lines.length ? lines.join("\n") : "（暂无日志）";
      if (atBottom || logForceBottom) {
        box.scrollTop = box.scrollHeight;
        logForceBottom = false;
      }
    }).catch(function () {});
  }
  $("btn-log-copy").addEventListener("click", function () {
    var text = ($("logbox").textContent || "").trim();
    if (!text || text === "读取中…") { toast("暂无日志可复制"); return; }
    copyText(text).then(function () { toast("已复制当前日志（" + text.split("\n").length + " 行）"); })
      .catch(function () { toast("复制失败，请手动选择日志文本", 2600); });
  });
  $("btn-log-open").addEventListener("click", function () { openTarget("logs"); });
  (function bindLogTabs() {
    var tabs = document.querySelectorAll("#log-tabs .tab");
    for (var i = 0; i < tabs.length; i++) {
      tabs[i].addEventListener("click", function (ev) {
        var btn = ev.currentTarget;
        for (var j = 0; j < tabs.length; j++) tabs[j].classList.remove("active");
        btn.classList.add("active");
        state.logName = btn.getAttribute("data-log");
        logForceBottom = true;
        loadLogs();
      });
    }
  })();

  /* ---------------- actions ---------------- */
  function act(name, label) {
    $("btn-start").disabled = true;
    $("btn-stop").disabled = true;
    toast(label + "…");
    api("/api/action", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: name })
    }).then(function (res) {
      if (res.error) {
        if (res.busy) toast(res.error, 2600);
        else toast("失败：" + res.error, 5000);
        setTimeout(pollStatus, 300);
        return;
      }
      if (res.starting) {
        state.action = res.action || "";
        setTimeout(pollStatus, 250);
        setTimeout(function () { pollStatus(); loadSetup(true); }, 900);
        setTimeout(function () { pollStatus(); loadNodes(); loadSetup(true); }, 2800);
        return;
      }
      toast(label + "完成");
      setTimeout(pollStatus, 300);
      setTimeout(function () { pollStatus(); loadNodes(); loadSetup(true); }, 1800);
    }).catch(function (e) {
      toast("失败：" + e, 4500);
      pollStatus();
    });
  }
  $("btn-start").addEventListener("click", function () { act("start", "启动中"); });
  $("btn-stop").addEventListener("click", function () { act("stop", "停止中"); });
  $("btn-quit").addEventListener("click", function () {
    confirmAction("退出 Sirocco？", "会先停止加速，正在使用的主机将断网。下次从桌面或开始菜单打开即可。", "退出程序", { danger: true }).then(function (ok) {
      if (!ok) return;
      act("stop", "正在退出");
      setTimeout(function () {
        if (window.__TAURI__ && window.__TAURI__.window) {
          window.__TAURI__.window.getCurrentWindow().close();
        } else {
          toast("已停止加速（浏览器页面无法自行关闭，直接关闭标签页即可）");
        }
      }, 1200);
    });
  });
  $("inject-mbps").addEventListener("keydown", function (ev) { if (ev.key === "Enter") { ev.preventDefault(); $("btn-save-speed").click(); } });
  $("btn-save-speed").addEventListener("click", function () {
    var v = Number($("inject-mbps").value) || 0;
    api("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ inject_mbps: v })
    }).then(function () {
      toast("已保存，重启后生效");
      act("restart", "重启中");
    }).catch(function (e) { toast("保存失败：" + e); });
  });

  /* ---------------- custom picker ---------------- */
  function createPicker(rootId, btnId, menuId, labelId, onSelect) {
    var root = $(rootId), btn = $(btnId), menu = $(menuId), label = $(labelId);
    var shell = menu.parentNode && menu.parentNode.classList && menu.parentNode.classList.contains("picker-shell") ? menu.parentNode : null;
    var picker = {
      root: root, btn: btn, menu: menu, label: label, onSelect: onSelect,
      groups: [], value: "", disabled: false, open: false, sig: "",
      set: function (groups, value, opts) {
        opts = opts || {};
        picker.groups = groups || [];
        picker.value = value == null ? "" : String(value);
        picker.disabled = !!opts.disabled;
        btn.disabled = picker.disabled;
        var sig = picker.groups.map(function (g) {
          return (g.label || "") + "::" + (g.options || []).map(function (o) {
            return [o.value, o.name || "", o.protocol || "", o.sub || "", o.udp ? 1 : 0].join("|");
          }).join(";");
        }).join("##") + "###" + picker.value + "###" + (opts.placeholder || "");
        if (sig !== picker.sig) {
          picker.sig = sig;
          menu.innerHTML = "";
          picker.groups.forEach(function (g) {
            if (!g.options || !g.options.length) return;
            if (g.label) {
              var gh = document.createElement("div");
              gh.className = "picker-group";
              gh.textContent = g.label;
              menu.appendChild(gh);
            }
            g.options.forEach(function (o) {
              var ob = document.createElement("button");
              ob.type = "button";
              var selected = o.value === picker.value;
              ob.className = "picker-opt" + (selected ? " selected" : "");
              ob.setAttribute("role", "option");
              ob.setAttribute("data-value", o.value);
              ob.setAttribute("aria-selected", selected ? "true" : "false");
              var h = "<span class='opt-text'><span class='opt-name'>" + esc(o.name || o.value) + "</span>";
              if (o.sub) h += "<span class='opt-sub'>" + esc(o.sub) + "</span>";
              h += "</span>";
              if (o.protocol) h += "<span class='opt-proto'>" + esc(o.protocol) + "</span>";
              if (o.udp) h += "<span class='badge udp'>UDP 友好</span>";
              h += "<span class='opt-check'>" + (selected ? "✓" : "") + "</span>";
              ob.innerHTML = h;
              ob.addEventListener("click", function (ev) {
                ev.stopPropagation();
                picker.close();
                if (picker.onSelect) picker.onSelect(o.value, o);
              });
              menu.appendChild(ob);
            });
          });
        }
        var found = null;
        picker.groups.forEach(function (g) {
          (g.options || []).forEach(function (o) {
            if (o.value === picker.value && !found) found = o;
          });
        });
        if (found) {
          label.innerHTML = found.btnHtml || ("<span class='opt-name'>" + esc(found.name || found.value) + "</span>");
        } else {
          label.innerHTML = "<span class='opt-name'>" + esc(opts.placeholder || picker.value || "—") + "</span>";
        }
      },
      openMenu: function () {
        if (picker.disabled) return;
        if (openPicker && openPicker !== picker) openPicker.close();
        picker.open = true;
        if (shell) {
          // 挂到 body + fixed 定位：不被 panel 的 clip-path 裁、不被别的 panel 盖住，深浅色一致
          var r = btn.getBoundingClientRect();
          if (shell.parentNode !== document.body) document.body.appendChild(shell);
          menu.style.maxHeight = Math.min(370, Math.max(160, window.innerHeight - r.bottom - 18)) + "px";
          shell.style.left = Math.round(r.left) + "px";
          shell.style.top = Math.round(r.bottom + 6) + "px";
          shell.style.width = Math.round(r.width) + "px";
          shell.hidden = false;
        }
        menu.hidden = false;
        btn.setAttribute("aria-expanded", "true");
        openPicker = picker;
        var sel = menu.querySelector(".picker-opt.selected");
        if (sel && sel.scrollIntoView) {
          try { sel.scrollIntoView({ block: "nearest" }); } catch (e) {}
        }
      },
      close: function () {
        picker.open = false;
        menu.hidden = true;
        if (shell) shell.hidden = true;
        btn.setAttribute("aria-expanded", "false");
        if (openPicker === picker) openPicker = null;
      },
      toggle: function () { if (picker.open) picker.close(); else picker.openMenu(); }
    };
    btn.addEventListener("click", function (ev) { ev.stopPropagation(); picker.toggle(); });
    btn.addEventListener("keydown", function (ev) {
      if (ev.key === "ArrowDown" || ev.key === "Enter" || ev.key === " ") {
        ev.preventDefault();
        picker.openMenu();
        var first = menu.querySelector(".picker-opt.selected") || menu.querySelector(".picker-opt");
        if (first) first.focus();
      }
    });
    menu.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape") { picker.close(); btn.focus(); }
      else if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
        ev.preventDefault();
        var opts = Array.prototype.slice.call(menu.querySelectorAll(".picker-opt"));
        var idx = opts.indexOf(document.activeElement);
        var next = ev.key === "ArrowDown" ? Math.min(opts.length - 1, idx + 1) : Math.max(0, idx - 1);
        if (opts[next]) opts[next].focus();
      }
    });
    return picker;
  }

  function initPickers() {
    nodePicker = createPicker("node-picker", "node-picker-btn", "node-picker-menu", "node-picker-label",
      function (value) { changeNode(value); });
    modePicker = createPicker("mode-picker", "mode-picker-btn", "mode-picker-menu", "mode-picker-label",
      function (value) { changeMode(value); });
    document.addEventListener("click", function (ev) {
      if (!openPicker) return;
      // 菜单被挂到 body 上：点在菜单里不算外部点击（选项自己的 click 会先处理完再关闭）
      var insideMenu = openPicker.menu && openPicker.menu.parentNode && openPicker.menu.parentNode.contains(ev.target);
      if (!openPicker.root.contains(ev.target) && !insideMenu) openPicker.close();
    });
    var mainEl = document.querySelector(".main");
    if (mainEl) mainEl.addEventListener("scroll", function () { if (openPicker) openPicker.close(); }, { passive: true });
    window.addEventListener("resize", function () { if (openPicker) openPicker.close(); });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && openPicker) { var p = openPicker; p.close(); if (p.btn) p.btn.focus(); }
    });
  }

  /* ---------------- boot ---------------- */
  initPickers();
  route();
  pollStatus();
  pollTraffic();
  loadSetup(true);
  startConflictPoll();
  var lastWakeRefresh = 0;
  function refreshAfterWake() {
    // 熄屏/休眠恢复时 visibilitychange 和 focus 常一起触发：去重，避免同一秒打 4-6 个请求
    var t = Date.now();
    if (t - lastWakeRefresh < 800) return;
    lastWakeRefresh = t;
    pollConflicts(); pollStatus(); pollTraffic(); pollHostStatus();
  }
  document.addEventListener("visibilitychange", function () { if (!document.hidden) refreshAfterWake(); });
  window.addEventListener("focus", refreshAfterWake);
  setInterval(pollStatus, 1500);
  setInterval(pollTraffic, 1000);
  setInterval(function () {
    if (!state.setupBusy && !state.subBusy && !state.coreBusy) loadSetup();
  }, 8000);
  setInterval(function () { if (state.page === "dashboard" && !state.subBusy) loadNodes(); }, 6000);
  setInterval(function () { if (state.page === "logs") loadLogs(); }, 2500);
})();
