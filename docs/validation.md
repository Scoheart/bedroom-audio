# 验证说明

在 Windows x64 与 Python 3.12 环境执行。命令均从应用仓库根目录运行。完整依赖安装步骤见 [README](../README.md)。

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m unittest discover -s tests -v
& $py src/build.py
& $py tests/smoke_package.py
$env:BEDROOM_TEST_EXE = (Resolve-Path dist\BedroomAudio\bedroom.exe).Path
& $py -m unittest discover -s tests -v
Remove-Item Env:BEDROOM_TEST_EXE
```

| 测试 | 验证内容 |
| --- | --- |
| `test_control.py` | 独立模拟进程、并发启动、跨进程增量调音、指定输出、静音恢复、重连、回执被覆盖、错误码、超时、JSON 行、配置迁移、双视图路径和离屏 Qt 控制 |
| `test_engine_contract.py` | 使用真实音频会话循环、状态写入与 API，替换音频采集、系统输出、网络连接及音箱。检查旧指令隔离、两台确认、部分拒绝后不保存错误音量 |
| `test_configuration.py`、`test_device_setup.py` | 名单校验、同组检查、缓存过滤、备份与隐私字段 |
| `test_audio.py`、`test_pair_fanout.py`、`test_stream_edges.py` | ALAC 有符号双声道、时钟、延迟协商、重传、同一 PCM 时间线、不同序列号、队列和停止信号 |
| `smoke_package.py` | ZIP 与摘要、资源及依赖、中文目录、控制台入口、预置停止信号的打包工作进程。自检只读 Windows 端点，不打开播放流 |

仅安装 `requirements-core.txt` 时可执行 `python -m unittest discover -s tests -p test_engine_contract.py` 检查核心链路。真实转发、实际听感、蓝牙切换和管理员网络修复需要另行安排实机验证。不要在用户通话或播放期间做这些操作。
