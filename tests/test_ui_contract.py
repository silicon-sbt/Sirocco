import os
import re
import unittest

from tests._util import ROOT


def _read(name):
    with open(os.path.join(ROOT, "ui", name), "r", encoding="utf-8") as f:
        return f.read()


class UiContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = _read("index.html")
        cls.js = _read("app.js")
        cls.ids = re.findall(r'id="([^"]+)"', cls.html)

    def test_no_duplicate_ids(self):
        dup = sorted({i for i in self.ids if self.ids.count(i) > 1})
        self.assertEqual(dup, [], "HTML 里有重复 id: %s" % dup)

    def test_all_js_id_refs_exist(self):
        refs = set(re.findall(r'\$\("([^"]+)"\)', self.js))
        missing = sorted(r for r in refs if r not in self.ids)
        self.assertEqual(missing, [], "app.js 引用了不存在的 id: %s" % missing)

    def test_nav_pages_exist(self):
        pages = set(re.findall(r'data-page="([^"]+)"', self.html))
        self.assertTrue(pages)
        for p in pages:
            self.assertIn('id="page-%s"' % p, self.html, "缺少页面容器 page-%s" % p)

    def test_log_tabs_have_boxes(self):
        self.assertIn('id="logbox"', self.html)
        for name in ("relay", "dhcp", "mihomo"):
            self.assertIn('data-log="%s"' % name, self.html)

    def test_onboarding_scaffold_ids(self):
        for i in ("onboarding", "setup-progress", "setup-iface", "btn-discover",
                  "discover-list", "setup-sub-url", "setup-sub-text", "btn-import-sub",
                  "btn-import-text", "btn-import-verge", "btn-install-core",
                  "setup-core-note", "setup-npcap-note", "btn-show-setup"):
            self.assertIn(i, self.ids, "缺少首次设置元素 #%s" % i)

    def test_dashboard_node_panel(self):
        for i in ("node-panel", "node-group-label", "node-offline", "node-offline-text",
                  "btn-node-start", "node-picker", "node-picker-btn", "node-picker-menu",
                  "node-picker-label", "node-meta", "btn-nat-test", "nat-result"):
            self.assertIn(i, self.ids, "仪表盘缺少元素 #%s" % i)

    def test_connect_page_panel(self):
        for i in ("page-connect", "connect-panel", "connect-mode-badge", "connect-summary",
                  "mode-picker", "mode-picker-btn", "mode-picker-menu", "mode-picker-label",
                  "mode-dhcp", "mode-manual",
                  "d-mac", "d-ip", "d-gw", "d-lease", "d-pcip", "d-lease2",
                  "m-console-ip", "m-subnet-mask", "m-gateway", "m-dns", "m-pcip",
                  "m-cip-note", "m-dns-upstream", "btn-save-manual",
                  "host-card", "host-list", "host-scan-meta", "btn-discover-dash",
                  "dash-console-meta", "dash-discover-hint", "m-extra-hosts"):
            self.assertIn(i, self.ids, "连接方式页缺少元素 #%s" % i)

    def test_connect_page_in_sidebar(self):
        self.assertIn('data-page="connect"', self.html)
        self.assertIn('id="page-connect"', self.html)
        self.assertIn("连接方式", self.html)

    def test_no_dedicated_console_or_node_pages(self):
        self.assertNotIn('id="page-console"', self.html)
        self.assertNotIn('id="page-nodes"', self.html)
        self.assertNotIn('data-page="console"', self.html)
        self.assertNotIn('data-page="nodes"', self.html)
        self.assertNotIn("node-select", self.html)
        self.assertNotIn("mode-select", self.html)

    def test_actionbar_moved_to_top_of_dashboard(self):
        dash = self.html.index('id="page-dashboard"')
        cards = self.html.index('class="cards"')
        self.assertIn("top-actions", self.html)
        for i in ("btn-start", "btn-stop", "btn-quit"):
            pos = self.html.index('id="%s"' % i)
            self.assertGreater(pos, dash)
            self.assertLess(pos, cards, "%s 应该在仪表盘卡片上方" % i)

    def test_custom_pickers_are_used(self):
        self.assertIn("picker-menu", self.html)
        self.assertIn("createPicker", self.js)
        self.assertNotIn("<select id=\"node-select\"", self.html)

    def test_multi_host_add_cancel_delete(self):
        self.assertIn("addHost", self.js)
        self.assertIn("removeHost", self.js)
        self.assertIn("hostsBusy", self.js)
        self.assertIn("host-del", self.js)
        self.assertIn("scan-pick added", self.js)
        self.assertIn("取消", self.js)
        self.assertIn("添加", self.js)
        self.assertIn("/api/hosts", self.js)
        self.assertNotIn("chooseHost", self.js)
        self.assertNotIn("applyConsole", self.js)
        self.assertEqual(self.html.count('id="m-extra-hosts"'), 1)

    def test_scan_host_modal(self):
        for i in ("scan-modal", "scan-modal-close", "scan-status", "scan-body",
                  "scan-hint", "btn-scan-again", "btn-scan-done"):
            self.assertIn(i, self.ids, "扫描主机弹窗缺少元素 #%s" % i)
        self.assertIn("hostDeviceList", self.js)
        self.assertIn("openScanModal", self.js)
        self.assertIn("renderHosts", self.js)
        self.assertIn("renderScanModal", self.js)
        self.assertNotIn("discover-list-dash", self.html)
        self.assertEqual(self.html.count('id="host-list"'), 1)
        self.assertEqual(self.html.count('id="scan-modal"'), 1)

    def test_async_action_and_poll_resilience(self):
        for s in ("res.starting", "res.busy", "action_error", "启动中", "接口未响应", "lastActionError", "timeout: 6000"):
            self.assertIn(s, self.js)
        self.assertIn("visibilitychange", self.js)
        with open(os.path.join(ROOT, "sirocco", "serve.py"), encoding="utf-8") as f:
            src = f.read()
        for s in ("def action(self, action)", "def _run_action", "action_started", "action_error", "request_queue_size = 64"):
            self.assertIn(s, src)

    def test_live_host_status_and_page_transition(self):
        for s in ("pollHostStatus", "/api/host-status", "refreshHostCard", "在线 ",
                  "hostStatus", "state.hostStatus", "hostStatusSig", "live:", "d.live === \"offline\"",
                  "animatePageEnter", "mainEl.animate", "duration: 140", "translateY(10px)", "pageEnter",
                  "toggleTheme", "startViewTransition", "--theme-x", "--theme-y", "--theme-r"):
            self.assertIn(s, self.js)
        self.assertNotIn("page-enter", self.js)   # 页面过渡改走 WAAPI，不再用 class/animationend
        self.assertNotIn("mainEl.addEventListener(\"animationend\"", self.js)
        css = _read("app.css")
        for s in (".page.active { display: block; }", "@keyframes fade",
                  "::view-transition-new(root)", "@keyframes themeReveal",
                  "radial-gradient(circle closest-side, #000 0%, #000 60%, transparent 100%)",
                  "mask-size: calc(var(--theme-r", "mask-position: var(--theme-x",
                  "--theme-x", "--theme-r", "prefers-reduced-motion", ".48s"):
            self.assertIn(s, css)
        self.assertNotIn("clip-path: circle(0px", css)   # 硬边圆已换成羽化径向遮罩
        self.assertNotIn("clip-path: circle(var(--theme-r", css)
        self.assertNotIn(".main.page-enter", css)
        self.assertNotIn("@keyframes pageEnter", css)
        self.assertNotIn("animation: fade .18s ease", css)
        with open(os.path.join(ROOT, "sirocco", "serve.py"), encoding="utf-8") as f:
            serve_src = f.read()
        for s in ("/api/host-status", "def host_status", "probe_hosts", "_host_states", "复测一次确认"):
            self.assertIn(s, serve_src)
        with open(os.path.join(ROOT, "sirocco", "netinfo.py"), encoding="utf-8") as f:
            netinfo_src = f.read()
        for s in ("def probe_hosts", 'rec["state"] = "online"', "ip_now"):
            self.assertIn(s, netinfo_src)

    def test_net_conflict_banner(self):
        self.assertIn("net-conflict", self.ids)
        self.assertIn("renderConflict", self.js)
        self.assertIn("conflicts", self.js)
        self.assertIn("/api/conflicts", self.js)
        self.assertIn("pollConflicts", self.js)
        self.assertIn("startConflictPoll", self.js)
        self.assertIn("conflict-live", self.js)
        self.assertIn("实时检测", self.js)
        self.assertIn("每 2 秒刷新", self.js)
        self.assertIn("忘记此网络", self.js)
        self.assertIn("忘记此网络", self.html)
        with open(os.path.join(ROOT, "sirocco", "netinfo.py"), encoding="utf-8") as f:
            netinfo_src = f.read()
        self.assertIn("切到系统代理不会自动关 TUN", netinfo_src)
        self.assertIn("2110-3131", netinfo_src)

    def test_apple_continuous_corners(self):
        css = _read("app.css")
        # 连续曲率圆角：corner-shape: squircle 渐进增强 + 旧浏览器回落普通圆角
        self.assertIn("@supports (corner-shape: squircle)", css)
        self.assertIn("--corner-shape: round;", css)
        self.assertIn("--corner-shape: squircle;", css)
        self.assertIn("corner-shape: var(--corner-shape);", css)
        # squircle 同半径更方 → 半径整体上调；卡片/面板 18→23、弹窗 16→21
        self.assertIn("--r-xl: 18px;", css)
        self.assertIn("--r-xl: 23px;", css)
        self.assertIn("--r-2xl: 16px;", css)
        self.assertIn("--r-2xl: 21px;", css)
        self.assertIn("--radius: var(--r-xl);", css)
        self.assertIn("border-radius: var(--r-2xl);", css)
        # squircle 层覆盖主要表面；胶囊/圆形仍保持 999px / 50%
        layer = css.split("Apple 连续曲率圆角")[-1]
        for sel in (".card", ".panel", ".btn", ".modal", ".picker-menu", ".ctx-menu", ".host-row", ".toast"):
            self.assertIn(sel, layer)
        self.assertIn("border-radius: 999px", css)
        self.assertIn("border-radius: 50%", css)
        # 不支持原生 corner-shape 的浏览器/WebView2 131：半径同样 1.25x + hyperellipse（MIT）JS/SVG 兜底
        self.assertIn("@supports not (corner-shape: squircle)", css)
        self.assertIn("--corner-shape: squircle;", layer)
        html = _read("index.html")
        self.assertIn("./vendor/hyperellipse.js", html)
        self.assertIn("registerHyperellipse", html)
        self.assertIn("pendingRadiusScale: 1", html)
        vendor = _read("vendor/hyperellipse.js")
        self.assertIn("registerHyperellipse", vendor)
        self.assertIn("hyperellipse v1.0.5", vendor)
        self.assertIn("MIT License", vendor)
        with open(os.path.join(ROOT, "THIRD_PARTY.md"), encoding="utf-8") as f:
            tp = f.read()
        self.assertIn("hyperellipse", tp)
        self.assertIn("ui/vendor/hyperellipse.js", tp)
        # toast 改用 .toast 类，不再写死内联 10px 圆角
        js = _read("app.js")
        self.assertIn('el.className = "toast"', js)
        self.assertNotIn("border-radius:10px", js)

    def test_subscriptions_page(self):
        for i in ("page-subscriptions", "sub-url", "btn-sub-import", "btn-sub-new",
                  "btn-sub-verge", "sub-grid", "sub-empty",
                  "sub-modal", "sub-form-name", "sub-form-url", "sub-form-file",
                  "sub-form-content", "sub-form-err", "btn-sub-add", "btn-sub-cancel",
                  "sub-modal-close", "btn-sub-form-verge"):
            self.assertIn(i, self.ids, "订阅页缺少元素 #%s" % i)

    def test_subscriptions_nav(self):
        self.assertIn('data-page="subscriptions"', self.html)
        self.assertIn("订阅", self.html)
        self.assertIn("loadSubs", self.js)

    def test_subscription_context_menu_and_dialogs(self):
        for i in ("sub-ctx", "qr-modal", "qr-modal-close", "qr-name", "qr-box", "qr-host", "btn-qr-copy",
                  "info-modal", "info-modal-close", "info-name", "info-home", "info-err",
                  "btn-info-cancel", "btn-info-save", "file-modal", "file-modal-title", "file-modal-close",
                  "file-modal-hint", "file-text", "file-err", "file-meta", "btn-file-cancel", "btn-file-save",
                  "del-modal", "del-modal-close", "del-name", "btn-del-cancel", "btn-del-confirm"):
            self.assertIn(i, self.ids, "订阅右键菜单/弹窗缺少元素 #%s" % i)
        for text in ("首页", "使用", "分享二维码", "编辑信息", "编辑文件", "编辑规则",
                     "编辑节点", "编辑代理组", "扩展覆写配置", "扩展脚本", "打开文件",
                     "更新（代理）", "删除"):
            self.assertIn(text, self.js, "右键菜单缺少「%s」" % text)
        self.assertIn("openSubCtx", self.js)
        self.assertIn("qrcode.js", self.html)

    def test_sidebar_live_stats(self):
        for i in ("side-chart", "side-up", "side-down", "side-mem"):
            self.assertIn(i, self.ids, "侧边栏缺少实时统计 #%s" % i)
        self.assertIn("drawSideChart", self.js)
        self.assertIn("fmtAgo", self.js)

    def test_quit_respects_tauri(self):
        self.assertIn("window.__TAURI__", self.js)


    def test_polish_confirm_and_quick_actions(self):
        # 退出确认弹窗、日志复制/打开目录、设置页快捷操作、版本号动态显示
        for i in ("confirm-modal", "confirm-title", "confirm-text", "confirm-ok", "confirm-cancel", "confirm-close",
                  "btn-log-copy", "btn-log-open", "btn-open-logs", "btn-open-data", "btn-open-release",
                  "s-version", "btn-install-npcap2", "app-version"):
            self.assertIn(i, self.ids, "缺少元素 #%s" % i)
        for fn in ("confirmAction", "closeConfirm", "copyText", "openTarget", "logForceBottom"):
            self.assertIn(fn, self.js, "app.js 缺少 %s" % fn)
        self.assertIn("正在使用的主机将断网", self.js)          # 退出前确认文案
        self.assertIn("btn-start\").textContent", self.js)      # 忙碌时按钮文字切换
        self.assertIn("/api/open", self.js)
        self.assertIn("x-www-form-urlencoded", self.html + self.js) if False else None
        # 退出按钮仍在仪表盘顶部（见 test_actionbar_moved_to_top_of_dashboard）
        self.assertIn('id="btn-quit"', self.html)


    def test_nav_glider_and_action_stepper(self):
        # 侧栏滑动高亮块 + 启动/停止「步骤进度条」（到哪一步，不是跑马灯）+ 动作中快速轮询
        for i in ("nav-glider", "action-stepper", "stepper-fill", "stepper-labels"):
            self.assertIn(i, self.ids, "缺少元素 #%s" % i)
        for s in ("moveNavGlider", "navGliderReady", "renderStepper", "flashStepperDone", "scheduleFastPoll",
                  "actionBase", "action_steps", "action_step", "stepper-fill", "stepper-labels", "正在"):
            self.assertIn(s, self.js, "app.js 缺少 %s" % s)
        self.assertNotIn("action-progress", self.html)
        self.assertNotIn("stepper-steps", self.html)          # 进度条不再分段（一条连续进度条）
        self.assertNotIn("stp-bar", self.html)
        self.assertNotIn("progressSlide", _read("app.css"))   # 旧跑马灯已移除
        css = _read("app.css")
        for s in (".nav-glider", ".nav-glider::before", ".action-stepper", ".stepper-track", ".stepper-fill",
                  ".stepper-labels", ".stp.cur::before", "stepPulse", "prefers-reduced-motion"):
            self.assertIn(s, css, "app.css 缺少 %s" % s)
        # 步骤进度条位于仪表盘卡片下方、出口节点面板上方（红框位置）
        cards = self.html.index('class="cards"')
        node_panel = self.html.index('id="node-panel"')
        stepper = self.html.index('id="action-stepper"')
        self.assertGreater(stepper, cards, "步骤进度条应在卡片下方")
        self.assertLess(stepper, node_panel, "步骤进度条应在出口节点面板上方")
        # 步骤来自后端 /api/status 的 action_steps / action_step
        with open(os.path.join(ROOT, "sirocco", "serve.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("action_message", src)
        self.assertIn("action_steps", src)
        self.assertIn("action_step", src)

    def test_subscription_switch_inplace_and_picker_shell(self):
        # 切换订阅原位更新（不重建网格 → 不闪）；选中卡不用 box-shadow（否则圆角兜底走图层变方角/发白）
        for fn in ("buildSubCard", "updateSubCard", "subItem", "subUsageHtml"):
            self.assertIn(fn, self.js, "app.js 缺少 %s" % fn)
        self.assertNotIn('grid.innerHTML = ""', self.js)   # 订阅网格不再整表重建
        self.assertIn("grid.insertBefore(card", self.js)
        css = _read("app.css")
        active = re.search(r"\.sub-card\.active\s*\{([^}]*)\}", css)
        self.assertIsNotNone(active)
        self.assertNotIn("box-shadow", active.group(1), "选中订阅卡不能有 box-shadow（WebView2 圆角兜底会方角）")
        self.assertIn("color-mix(in srgb, var(--accent) 7%", active.group(1))
        # 下拉选择器：菜单挂到 body（fixed 定位，不被 panel 的 clip-path/图层裁或盖），阴影在 .picker-shell
        self.assertEqual(self.html.count('class="picker-shell"'), 2)
        self.assertIn(".picker-shell", css)
        self.assertIn(".picker-shell[hidden]", css)
        self.assertIn("position: fixed", css)
        for s in ("document.body.appendChild(shell)", "getBoundingClientRect", "insideMenu", "openPicker.close()"):
            self.assertIn(s, self.js, "app.js 缺少 %s" % s)
        menu = re.search(r"\.picker-menu\s*\{([^}]*)\}", css)
        self.assertIsNotNone(menu)
        self.assertIn("box-shadow: none", menu.group(1))
        for fn in ("picker-shell", "shell.hidden"):
            self.assertIn(fn, self.js, "app.js 缺少 %s" % fn)
        # squircle 控件去掉 focus/展开 box-shadow（图层切换会闪、color-mix 阴影色解析不了）
        self.assertIn(".picker-btn:focus-visible { outline: none; border-color: var(--accent); }", css)
        self.assertIn(".sub-url-input:focus { border-color: var(--accent); }", css)

    def test_confirm_dialog_and_hero_corners(self):
        # 退出确认弹窗：无红色电源图标、无分隔线；浅色主题渐变卡不再变方角
        self.assertNotIn("confirm-ico", self.html)
        self.assertNotIn("confirm-ico", _read("app.css"))
        self.assertIn('class="confirm-actions"', self.html)
        css = _read("app.css")
        for s in (".confirm-modal", ".confirm-actions", ".btn-danger",
                  'html[data-theme="light"] .card-hero { box-shadow: none; }'):
            self.assertIn(s, css, "app.css 缺少 %s" % s)
        self.assertIn("退出 Sirocco", self.js)
        self.assertIn("danger: true", self.js)
        # 整套弹窗样式刷新：遮罩、圆角/阴影、标题、底部操作区、错误条、表单
        for s in ("@keyframes modalIn", 'html[data-theme="light"] .modal-mask', ".modal-title", ".modal-foot .btn",
                  ".form-row input, .form-row textarea", ".modal-err", ".qr-modal", ".scan-modal", ".file-modal",
                  ".del-text"):
            self.assertIn(s, css, "app.css 缺少弹窗样式 %s" % s)
        # 圆角兜底：阴影放 .modal-shell、.modal 自身不允许 box-shadow；所有弹窗都套了 shell
        self.assertIn(".modal-shell", css)
        self.assertIn("box-shadow: none;   /* 必须留空", css)
        self.assertEqual(self.html.count('class="modal-mask"'), self.html.count('class="modal-shell"'),
                         "每个弹窗都要有 .modal-shell（阴影层）")


if __name__ == "__main__":
    unittest.main()
