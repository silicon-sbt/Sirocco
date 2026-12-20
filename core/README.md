# core/ —— mihomo 内核与 geodata 本地缓存

`core/` 用来存放 **mihomo 内核** 与 **geodata 规则数据**。这些文件体积大，且属于第三方二进制/数据，**不进入 git 仓库**（仓库里只保留本 README）。

## 一键安装

在仓库根目录运行：

```powershell
python sirocco.py core --install
```

该命令（实现见 `sirocco/corefetch.py`）会：

1. 查询 `MetaCubeX/mihomo` 的最新 Release，下载 Windows amd64 官方内核（优先 `compatible` 版）并解压为 `core/mihomo.exe`；
2. 查询 `MetaCubeX/meta-rules-dat` 的最新 Release，下载 geodata 到 `core/`：
   - `Country.mmdb`（必选）
   - `geoip.dat`（必选）
   - `geosite.dat`（必选）
   - `ASN.mmdb`（可选，对应上游 `GeoLite2-ASN.mmdb`）
3. 把内核的 tag、资产名、下载地址、SHA-256、大小、下载时间写入 `core/VERSION`（JSON）。

已存在的文件默认跳过；`python sirocco.py core --install --force` 强制重新下载。
`python sirocco.py core` 或 `python sirocco.py core --check` 只检查当前状态，不下载。

> 安装时需要能访问 GitHub API 与 GitHub Release 下载地址（`api.github.com`、`github.com`、`objects.githubusercontent.com` 等）。
> 直连失败（超时/空回复）时会自动回退到镜像 `https://gh-proxy.org/`、`https://gh-proxy.com/`；
> 也可以用环境变量 `SIROCCO_GH_PROXY=https://你的镜像/` 覆盖镜像前缀（逗号分隔多个）。geodata 会校验上游 sha256；mihomo 二进制没有上游校验和，下载后会记录 SHA-256 到 `core/VERSION`，可用 `core/VERSION` 复核。

## 手动安装

也可以自行从官方 Release 下载，把以下文件放进 `core/`：

- `mihomo.exe` —— <https://github.com/MetaCubeX/mihomo/releases>
- `Country.mmdb`、`geoip.dat`、`geosite.dat`（可选 `ASN.mmdb`）—— <https://github.com/MetaCubeX/meta-rules-dat/releases>

## 内核查找优先级

`sirocco` 按以下顺序查找 mihomo 可执行文件（`sirocco/config.py` 的 `find_mihomo_binary()`，候选路径见 `mihomo_candidates()`）：

1. `config.yaml` 中的 `mihomo.binary`（非 `auto` 时生效；相对路径相对仓库根目录）
2. `core/mihomo.exe`（**推荐**，`core --install` 的安装位置）
3. `tools/mihomo/bin/mihomo.exe`（旧的手动放置位置）
4. 已安装的 Clash Verge 自带内核（`C:\Program Files\Clash Verge\verge-mihomo.exe` 等常见安装位置）
5. `PATH` 中的 `mihomo` / `mihomo.exe` / `verge-mihomo` / `verge-mihomo.exe`

命中 `core/mihomo.exe` 时，`doctor` 与界面会标记为「自带内核」。如果都没找到，运行 `python sirocco.py core --install`，或在 `config.yaml` 里填写 `mihomo.binary`。

## geodata 查找

运行期生成边车配置时（`sirocco/mihomo.py` 的 `prepare()`），若 `run/mihomo/` 下缺少 geodata，会按以下顺序从这些目录复制：

1. `core/`
2. `tools/mihomo/`
3. Clash Verge 的 profile 目录（`%APPDATA%\io.github.clash-verge-rev.clash-verge-rev`）

`python sirocco.py doctor` 会检查内核与 geodata 是否齐全；缺失时运行 `python sirocco.py core --install`。

## 许可

- mihomo：GPL-3.0，源码 <https://github.com/MetaCubeX/mihomo>（内核源码位于 `Alpha` 分支，详见根目录 [THIRD_PARTY.md](../THIRD_PARTY.md)）。
- geodata（meta-rules-dat）：GPL-3.0，<https://github.com/MetaCubeX/meta-rules-dat>。
- 本项目整体 GPL-3.0，见 [LICENSE](../LICENSE)。
