# 排障与卸载

## 查到的状态与窗口不同

先核对是否传了 `--data-dir`，以及 `status` 中的 `legacy`、`running`、`pid`、`output` 和 `route`。同一用户、同一数据目录的新版入口共享会话。若某个宿主把 LocalAppData 映射到自己的缓存，旧目录可能保留过期状态。

查找旧进程时，程序先检查启动参数，再检查目录里的 PID 与心跳。必要时尝试本机驱动器的 localhost 视图。访问失败时请从普通 Windows 终端运行，无需为程序开启共享。有两个活动会话或配置属于不同音箱时，先核对来源，避免启动重复转发。

旧版本的设备配置可用 `bedroom.exe migrate` 导入。迁移只合并同一音箱对的本机视图，按文件更新时间选择偏好和绑定。目标已有配置时不会覆盖。更换音箱后重新打开桌面窗口以刷新设备名称。

## 发现不到音箱或只有一只在线

检查两台音箱是否已在「家庭」中配对，电脑与音箱是否在可互通的局域网，再运行 `bedroom.exe discover` 和 `bedroom.exe refresh`。检查访客网络隔离、VPN、代理与多网卡路由。本项目没有通用的 PIN 或密码配对流程。接收端必须允许当前播放方式。

`devices` 里的 `online` 表示最近能访问，`connected` 表示转发中有有效反馈。只有一台可达时允许单台转发。另一台恢复后可在方便时运行 `restart --wait 30`，或点击界面中的 HomePod 重新连接。重建会话会短暂中断声音。

## 网络许可与声音

- 打包版出现 UDP 校时超时时，可由用户点击「修复网络许可」。先核验音箱身份，再请求 Windows 管理员确认。脚本仅为当前 BedroomAudio.exe 和通过核验的私有 IPv4 地址设置 UDP 入站规则。不同路径的程序共用同名规则，更新规则可能影响旧版，请避开正在使用的会话。
- 若 `state=streaming` 但 `playing=false`，先核对当前输出。系统或播放器可能已手动切换设备。检查采集电平、独占模式、播放器单独的输出设置和静音状态。试用兼容或稳定模式。调度毫秒数不等同于实测端到端延迟。
- 选择有线输出前，先将其设为 Windows 默认播放设备并运行 `bedroom.exe bind wired`。耳机请选择立体声播放端点。若有多个同名端点，用 `bind airpods` 或 `bind airpods_pro` 绑定当前端点。
- 无法启动时查看数据目录的 `startup-error.log`、`worker-output.log`、`audio.log`。日志可能包含设备名称或地址，不要直接上传。

## 卸载

先运行 `bedroom.exe stop`，退出窗口，再移除便携目录。保留 `%USERPROFILE%\.bedroom-audio` 可继续使用原配置，删除会丢失设置和本机记录。如曾授权网络修复，确认其他版本不再需要后，可在 Windows 防火墙中移除「Bedroom Audio - HomePod UDP」规则。
