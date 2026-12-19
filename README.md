# Bedroom Audio · 卧室音频

把 Windows 系统声音通过 AirPlay 2 发到一对 HomePod，或切换到有线音箱、AirPods Max、AirPods Pro。桌面窗口、命令行和本地 API 共用一个转发进程。可以用脚本启动，打开窗口看状态，再从终端停止。

当前源码面向 Windows x64 和 Python 3.12。旧版 v0.1.0 的下载包使用旧界面，不含这里的命令行。新版可按下文自行构建。

## 先用起来

把便携包完整解压。保留 `_internal` 和 `LICENSES`，在解压后的 `BedroomAudio` 目录打开 PowerShell。

```powershell
.\bedroom.exe status
.\bedroom.exe outputs
.\bedroom.exe devices
```

这三条只读命令分别查询会话、Windows 输出、已选音箱。`devices` 与 `outputs` 可能显示局域网信息或自定义设备名称。分享输出前请脱敏。

- **从旧版迁移**。等通话和播放结束后退出旧版，运行 `.\bedroom.exe migrate`。它从旧版 LocalAppData 目录读取音箱选择、音量、延迟与已有的输出绑定，写入新的用户配置目录，不复制地址缓存、日志或运行指令。目标已有配置时会拒绝覆盖。可用 `migrate --source "旧版数据目录"` 指定来源。
- **首次使用**。在 Apple「家庭」中把两台音箱配成立体声对。双击 `BedroomAudio.exe`，选择两台音箱并保存。重新选择时先停止转发并关闭窗口，再运行 `Configure-HomePods.cmd`。也可以用下面的无界面命令。
- **开始播放**。电脑需要可用且唯一的 S/PDIF 数字输出，局域网允许访问音箱。点击「启动转发」或运行 `.\bedroom.exe start --wait 30`。握手成功后，程序会把 Windows 的控制台和多媒体默认播放设备切到 S/PDIF，并取消该端点的静音。通信角色保持原设置。通话期间请避免切换输出。
- **结束播放**。关闭新版窗口会保留转发。要停止请点「停止转发」或运行 `.\bedroom.exe stop`。停止后如需电脑播放，可另选 Windows 输出。旧版窗口仍按旧版规则管理其子进程。

## 不打开窗口

以下操作会改变配置或播放状态。示例 ID 是虚构值，首次配置时请替换为 `discover` 返回的两个实际 ID。已迁移的用户可跳过前两条。

```powershell
.\bedroom.exe discover
.\bedroom.exe configure AABBCCDDEE01 AABBCCDDEE02
.\bedroom.exe refresh
.\bedroom.exe volume set 25 --route homepod
.\bedroom.exe start --wait 30
.\bedroom.exe volume adjust +5 --route homepod
.\bedroom.exe volume adjust -5 --route homepod
.\bedroom.exe mute --route homepod
.\bedroom.exe unmute --route homepod
.\bedroom.exe stop
```

| 命令 | 行为 |
| --- | --- |
| `status`、`volume get` | 查询状态和当前控制目标。`remote_volume` 仅在转发中表示接收端音量，停止时为 `null`。 |
| `devices`、`discover`、`refresh` | 读取已选设备、搜索候选设备、重新核验并更新已选设备缓存。搜索不自动选择音箱。 |
| `start`、`restart`、`stop` | 复用或启动、重建、停止转发。启动默认等待进程报到，可加 `--wait 30` 等待进入 `streaming`，超时后可能仍会重连。 |
| `volume set N`、`volume adjust N` | 绝对值为 0 至 100 的整数。增量为 −100 至 100 的整数，结果限制在 0 至 100。 |
| `mute`、`unmute`、`toggle` | 静音、恢复、切换静音。HomePod 恢复最近的非零音量，原生输出使用对应端点的 Windows 静音状态。 |
| `outputs`、`output ROUTE` | 列出活动播放端点或选择输出。切换到原生输出会停止转发，目标离线时保留原会话。 |
| `bind ROUTE` | 先在 Windows 选中目标立体声输出，再绑定为 `wired`、`airpods` 或 `airpods_pro`。也可在对应页面的更多菜单里绑定。 |
| `latency MODE` | `realtime` 100 ms、`compatible` 150 ms（默认）、`low` 500 ms、`stable` 1500 ms。修改时会重启活动转发。实际调度还受接收端窗口和网络保护影响。 |

`ROUTE` 可取 `homepod`、`wired`、`airpods`、`airpods_pro`。调音和静音默认跟随当前页面对应的有效输出。自动化建议显式指定 `--route homepod`，避免碰到临时使用的耳机。原生音量只允许写入当前匹配的端点。有线输出首次需要绑定，耳机支持按名称识别。桌面选择离线耳机时会等待连接，命令行则立即报错。

## 脚本和本地 API

命令行默认输出一行 UTF-8 JSON。`ok` 为真时取 `result`，否则检查 `error.code` 和 `error.message`。退出码 0 表示成功，1 表示运行失败，2 表示输入或配置错误，3 表示超时。PowerShell 可用 `$LASTEXITCODE` 获取退出码。

```powershell
$s = .\bedroom.exe status | ConvertFrom-Json
if ($s.ok -and $s.result.playing) { $s.result.remote_volume }
```

需要持续收发时，启动 `bedroom.exe api`，通过标准输入、标准输出逐行交换 JSON。每个请求包含 `command`，可选 `id` 原样回传。单行错误不会结束会话。关闭输入流即可退出 API 客户端，音频进程继续运行。无监听端口，无需桌面窗口。

```powershell
@(
  '{"id":1,"command":"status"}'
  '{"id":2,"command":"volume","action":"get","route":"homepod"}'
  '{"id":3,"command":"devices"}'
) | .\bedroom.exe api
```

控制请求沿用同一命令名。例如 `{"command":"volume","action":"adjust","value":-5,"route":"homepod"}`、`{"command":"output","route":"wired"}`、`{"command":"start","wait":30}`。`configure` 用 `first` 与 `second`，`latency` 用 `mode`，`bind` 用 `route`，`migrate` 可传 `source`。

安装核心依赖后，也可在源码根目录设置 `$env:PYTHONPATH = "$PWD\src"`，直接调用同步 Python API。已有异步事件循环的应用可用 `asyncio.to_thread` 执行阻塞调用。

```python
from bedroom_audio import BedroomAudio, ControlError

audio = BedroomAudio()
print(audio.status())
print(audio.devices())
# 以下是写操作示例，按需启用
# audio.transition("start", wait=30)
# audio.volume("adjust", -5, route="homepod")
# audio.volume("mute", route="homepod")
# audio.volume("unmute", route="homepod")
# audio.transition("stop")
```

### 如何判断调音结果

- `receipt=confirmed` 表示工作进程收到了当前所有活动接收端的成功响应，或 Windows 已回读目标端点。它不能证明听感或实际出声。`connected` 给出反馈有效的音箱数，双箱转发应为 2。
- `receipt=saved` 表示停止状态下保存了下次启动的 HomePod 音量。连接未就绪时返回 `not_ready`。调音默认等 7 秒，可用 `--timeout` 指定 0 到 60 秒之间的正数。
- 发送方按数据目录串行处理写操作，包括相对音量的读取、计算和回执等待。工作进程核对 PID、接收会话和有效期，控制端核对请求 ID 与返回值。超时、进程更换、部分音箱拒绝和指令被覆盖都会报错。超时或部分失败可能已改变某只音箱，请先查询，避免盲目重放增量。
- 旧版正在工作时，默认入口会尝试核对真实 PID 并接入其文件协议，可查状态、调音或停止。旧版自身不使用新版互斥锁，请避免同时拖动旧版滑块。若返回 `profile_mismatch`，请从普通 Windows 终端核实旧会话。

## 本机文件

默认目录为 `%USERPROFILE%\.bedroom-audio`，避开打包宿主对 LocalAppData 的路径虚拟化。`config.json` 保存允许的音箱，`settings.json` 保存偏好，`devices.json` 是发现缓存。工作进程维护 `worker.json`、`status.json`、`audio.log`。不要手改运行文件或把目录提交到仓库。

若要自选目录，把 `--data-dir "目录"` 放在命令行子命令前。桌面用同一参数，Python 用 `BedroomAudio(data_dir=...)`。显式目录会跳过旧会话查找。**更换数据目录只隔离文件，仍会操作真实 Windows 输出和网络设备。** 不要为同一对音箱启动多个独立会话。

## 源码与 Windows 构建

从仓库根目录在 PowerShell 运行。仅使用 API、CLI 和音频工作进程可只安装核心依赖。

```powershell
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r requirements-core.txt
& $py src/cli.py status
```

使用 Qt 窗口、完整测试或构建时继续运行。

```powershell
& $py -m pip install -r requirements-lock.txt
& $py -m pip check
& $py -m unittest discover -s tests -v
& $py src/build.py
& $py tests/smoke_package.py
# 如需从源码打开窗口
& $py src/app.py
```

`dist\BedroomAudio` 内含两个入口和共享依赖。构建同时生成 ZIP 与 SHA-256 文件。请在重新构建前退出该目录的窗口并停止其转发。构建不会替换其他目录的安装或创建 Windows 服务。

详见 [排障与卸载](docs/troubleshooting.md)、[验证说明](docs/validation.md)、[第三方依赖](THIRD_PARTY_NOTICES.md) 和 [对应源码](THIRD_PARTY_SOURCES.md)。
