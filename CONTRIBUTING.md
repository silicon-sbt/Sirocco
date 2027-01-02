# 参与贡献 · Contributing to Sirocco

感谢愿意花时间改进 Sirocco！动手前先看这几条，可以让改动更快合入。

## 开始之前

- 先搜一下 [Issues](https://github.com/silicon-sbt/Sirocco/issues) 里是不是已经有同样的 bug / 想法；没有就开一个，说清场景与期望。
- **安全问题不要发公开 issue**，按 [SECURITY.md](SECURITY.md) 私下反馈。
- 提交 PR 前请先跑通测试；一次 PR 只做一件事，便于 review 与回滚。

## 开发环境

前置：Windows 10/11 x64、Python 3.10+、[Npcap](https://npcap.com/#download)。改桌面壳还需要 Node.js 与 Rust（Tauri 2）。安装包自带的 Python 是发布用的，开发时用你本机的 Python 即可。

```powershell
pip install -r requirements.txt
python -m unittest discover -s tests -q      # 338 个单元测试，约 15 秒
python sirocco.py serve                      # 后端 + 界面：http://127.0.0.1:18765
# 或双击 启动.bat（有桌面壳时拉起壳，没有就用 pythonw 起后端并开浏览器）
```

- 界面在 `ui/`，原生 HTML/CSS/JS，**没有前端构建链**；改完刷新页面即可。
- 桌面壳在 `shell/`（Tauri 2 / Rust）；构建方法见 [README · 从源码运行 / 构建](README.md#从源码运行--构建)。
- 打包发布：`python scripts/build_release.py`（详见 `--help`）。
- 架构、数据面、端口与设计取舍见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)；依赖清单见 [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)。

## 提交前检查

- [ ] `python -m unittest discover -s tests` 全部通过（Windows）
- [ ] 改动涉及界面：**浅色 / 深色** + **WebView2** 环境都看一眼（圆角兜底、弹窗、下拉菜单的坑在 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)）
- [ ] 改动涉及配置 / CLI：同步更新 README 与 `docs/`
- [ ] 日志 / 截图 / issue 里**先脱敏**：真实 MAC、内网 IP、订阅地址和节点凭据不要发出来

## 代码约定

- 后端以 Python 标准库为主；新增第三方依赖前先在 issue 里说明理由（依赖会进内置运行时与安装包）。
- 界面保持原生实现，不引入前端框架 / 构建链；第三方代码只放 `ui/vendor/` 并在 [THIRD_PARTY.md](THIRD_PARTY.md) 登记。
- 提交信息说清「改了什么、为什么」；PR 描述里贴测试结果与必要的截图。
- 不要提交 `config.yaml`、`logs/`、`run/`、`dist/`、`core/` 等本地产物（`.gitignore` 已覆盖）。

## 报告 Bug / 提功能

- 用 [Issue 模板](https://github.com/silicon-sbt/Sirocco/issues/new/choose)（Bug 报告 / 功能建议），把版本、系统、Npcap / WebView2、连接方式、节点协议和步骤写清楚。
- 日志在安装目录 `%LOCALAPPDATA%\Programs\Sirocco\logs\`（便携版在程序目录 `logs\`）下；发之前把 MAC / IP / 订阅信息删掉。

## 行为约定

- 保持友善、就事论事；不欢迎骚扰、人身攻击或与项目无关的内容。
- 评审对事不对人；维护者可以以「不符合项目范围 / 维护成本过高」为由婉拒改动。
