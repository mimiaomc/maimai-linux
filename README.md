# maimai DX Linux 原生运行方案 (maimai-linux)

无需 Wine / Proton，直接通过 Unity 原生 Linux Player + DXBC→SPIR-V→GLSL 离线着色器转译 + 原生 `.so` 插件替代层 + MelonLoader 引导补丁，在 Linux (x86_64) 上原生运行 *maimai DX*（`SDGB` / `Sinmai`）。

> **免责声明**
> 本仓库**仅包含**自主编写的 Linux 兼容层 C 源码、C# Mod、构建脚本、资产转译/补丁工具与配置模板，**不包含**任何 SEGA / Unity / MelonLoader / 第三方 Mod 的专有游戏文件、可执行程序、密钥或私服配置。

---

## 目录结构

```text
maimai-linux/
├── LICENSE                               # GNU Lesser General Public License v2.1 (LGPL-2.1)
├── Makefile                              # 原生 .so 插件、dxbc2spv 工具与 LinuxQrFix Mod 构建脚本
├── README.md                             # 本文档
├── config/
│   ├── net_config.ini.example            # ALL.Net 联网与机台号配置模板
│   ├── coin_config.ini.example           # 投币按键与免费游玩配置模板
│   ├── LinuxQrFix.ini.example            # 1P/2P 触摸串口、灯板串口与手台 HID 端口配置模板
│   ├── audio_config.ini.example          # 4 组立体声输出设备 (1P/2P 扬声器与耳机) 路由配置模板
│   ├── mono_config                       # Mono DLL 映射表 (-> Sinmai_Data/MonoBleedingEdge/etc/mono/config)
│   └── udev/
│       └── 99-maimai-controller.rules    # 触摸屏 / 手台 / 灯板串口与 hidraw udev 规则
├── scripts/
│   ├── install.sh                        # 一键部署编译产物、Unity Linux 运行库、配置模板并可选转译 Shader
│   └── run_game.sh                       # 游戏启动脚本（设置环境变量与 LD_PRELOAD 并启动 Sinmai.x86_64）
├── src/
│   ├── mods/LinuxQrFix/
│   │   ├── LinuxQrFix.cs                 # MelonLoader Mod：Linux 串口/HID/摄像头兼容与保活
│   │   └── LinuxQrFix.csproj             # C# 工程文件
│   ├── stubs/                            # 原生 Linux 插件与 Mono Stub 源码
│   │   ├── amdaemon_api.c                # -> libamdaemon_api.so (ALL.Net/投币/Aime/IO/文件系统等模拟)
│   │   ├── chimelib_dll.c                # -> libchimelib_dll.so (二维码登录协议与 curl 子进程通信)
│   │   ├── clHCA.c / clhca.h / clhca_data.h
│   │   ├── cri_audio.c / cri_audio.h     # CriAtom PulseAudio 音频输出与 HCA 软件解码
│   │   ├── cri_video.c / cri_video.h     # CriMana libvpx VP9 视频解码与 OpenGL 纹理更新
│   │   ├── cri_ware_unity.c              # -> libcri_ware_unity.so (CriWare Unity 插件主入口)
│   │   ├── cri_mana_vpx.c                # -> libcri_mana_vpx.so
│   │   ├── libgdiplus_stub.c             # -> libgdiplus.so (及其 .so.0 符号链接)
│   │   ├── libkernel32_stub.c            # -> libkernel32.so & libntdll.so
│   │   ├── preload_stub.c                # -> libPreLoad.so (MelonLoader/0Harmony 引导 + Mono 运行时修复)
│   │   ├── QR_Image.c                    # -> libQR_Image.so
│   │   └── v4l2_filter.c                 # -> libv4l2_filter.so (LD_PRELOAD：摄像头节点过滤 + 游戏内字体扫描)
│   └── tools/
│       └── dxbc2spv.c                    # 基于 libvkd3d-shader 将 Windows DXBC 转译为 SPIR-V
└── tools/
    ├── fetch_unity_linux_support.py      # 从 Unity 官方 CDN 自动下载并提取 2018.4.7f1 Linux Playback Support
    ├── patch_linux_player.py             # 对 Unity 2018.4.7f1 LinuxPlayer 应用 -force-glcore 6 字节补丁
    └── patch_game.py                     # 使用 dxbc2spv + spirv-cross 将游戏 Shader 转译为 Linux GLCore 资产
```

---

## 核心工作原理

1. **Unity LinuxPlayer + `-force-glcore` 补丁 (`tools/patch_linux_player.py`)**
   Windows 版 *Sinmai* 基于 **Unity 2018.4.7f1**。使用官方同版本 Linux Playback Support 中的 `LinuxPlayer`（`linux64_withgfx_nondevelopment_mono`）替换程序主体为 `Sinmai.x86_64`。由于游戏原资产构建自 Windows 编辑器，不包含 Linux OpenGL Core 目标标记，Unity 启动传入 `-force-glcore` 时会拒绝加载；`patch_linux_player.py` 在二进制检查点写入 6 字节跳转补丁，允许直接启用 GLCore 渲染。
2. **离线着色器转译 (`dxbc2spv` + `spirv-cross` + `tools/patch_game.py`)**
   遍历 `Sinmai_Data/Resources/unity_builtin_extra`、`globalgamemanagers.assets`、`resources.assets`，提取 Windows Direct3D DXBC 字节码，依次经由 `libvkd3d-shader` (`dxbc2spv`) 转成 SPIR-V、经由 `spirv-cross` 转成 GLSL 150，并针对 TextMeshPro SDF (`Distance Field`) 字体采样等特殊着色器做 `sdfBilinear` 修复后，作为平台 `15`（OpenGL Core）子程序重新压缩回 `.assets` 文件。
3. **原生插件与 Mono 兼容层 (`src/stubs/`)**
   - `libPreLoad.so`：注册崩溃信号处理器，打通 Linux 下 `MelonLoader/net35` 引导与 Mono `MAI2System.IniFile` 修复。
   - `libamdaemon_api.so` / `libchimelib_dll.so`：实现游戏所需的 AMDaemon、Aime 读卡器、ALL.Net (`net_config.ini`)、投币记账 (`coin_config.ini`) 与二维码通信（通过外部 `/usr/bin/curl` 执行 HTTPS 请求，避免与 Unity 内置库产生 OpenSSL 符号冲突）。
   - `libcri_ware_unity.so` / `libcri_mana_vpx.so`：基于 `libpulse-simple.so.0`、内嵌 HCA 解码与 `libvpx` + OpenGL 接管游戏音频与 PV 视频播放。
   - `libv4l2_filter.so`：作为 `LD_PRELOAD` 加载，在打开 `/dev/video*` 时过滤掉不支持彩色视频流的元数据节点，并在 Unity 扫描系统 `/usr/share/fonts` 时自动额外扫描游戏根目录的 `Fonts/`。
   - `config/mono_config` + `libgdiplus.so` / `libkernel32.so` / `libntdll.so` / `libQR_Image.so`：为 `.NET` / `P/Invoke` 提供 Linux 映射。
4. **`LinuxQrFix` Mod (`src/mods/LinuxQrFix/LinuxQrFix.cs`)**
   运行于 MelonLoader `net35` 环境下，负责摄像头探测、统一读取游戏根目录 `LinuxQrFix.ini` 中的串口与 HID 映射（`Touch1P`→`COM3`、`Touch2P`→`COM4`、`Led1P`→`COM21`、`Led2P`→`COM23`、`Hid1P`/`Hid2P`→`/dev/hidraw*`）、控制器（如 `2e3c:5750`）断连保活与按键兼容。

---

## 环境要求

### 1. 系统依赖（按使用场景区分）

#### A. 游戏运行时依赖（运行游戏必须）
- **显示与图形**：OpenGL Core 3.3+ 驱动（`libGL.so.1`）以及 **X11** 或 **Wayland + XWayland** 显示环境（Unity `2018.4.7f1` 依赖 X11 窗口接口，纯无 XWayland 的 Wayland 会话无法直接启动）
- **网络与压缩**：`curl`（`/usr/bin/curl`）、`zlib`（`libz.so.1`）
- **音频输出**：PulseAudio 或 `pipewire-pulse`（`libpulse-simple.so.0`）；如需配置多设备输出，可配合 `pactl` 查询设备名
- **视频解码**：`libvpx`（运行时自动探测 `libvpx.so.12` / `.11` / `.10` / `.9` / `.8` / `.7` / `.so` 及解码器 ABI）
- **基础运行库**：`glibc`、`libstdc++.so.6`、`libgcc_s.so.1`（桌面发行版通常自带）

#### B. 首次部署 / Shader 转译依赖（使用 Release 预编译包也需要）
- **Python 3 与转译库**：`python3`、`UnityPy`、`lz4`（例如 `pip install UnityPy lz4`，仅 `tools/patch_game.py` 需要；`--download-unity` 自动拉取 Unity 运行时仅依赖 Python 3 标准库与可选 `curl`，无需 `7z` / `xar` / `cpio`）
- **Shader 转译工具链**：
  - `libvkd3d-shader` 运行库（`libvkd3d-shader.so.1`，供 `dxbc2spv` 调用；如 Fedora: `libvkd3d-shader`，Debian/Ubuntu: `libvkd3d-shader1`）
  - `spirv-cross` 可执行文件（发行版包或从 [KhronosGroup/SPIRV-Cross](https://github.com/KhronosGroup/SPIRV-Cross) 源码编译）

#### C. 源码编译依赖（仅自行 `make` 编译需要，使用 Release 预编译包可跳过）
- **C 编译工具**：`gcc`、`make`
- **vkd3d 开发头文件**：`libvkd3d-shader` 开发包（如 Fedora: `vkd3d-devel` / `libvkd3d-shader-devel`；Debian/Ubuntu: `libvkd3d-shader-dev`）
- **C# 编译器（二选一，用于编译 `LinuxQrFix.dll`）**：
  - `.NET SDK`（`dotnet`，自动调用 SDK 内置的 `Roslyn/bincore/csc.dll`，无需联网拉取 NuGet 包）
  - 或 Mono C# 编译器（`mcs`）

### 2. 需要自备的外部游戏/运行时文件

请事先准备一个完整的 *SDGB* 游戏目录（以下记作 `<GAME_DIR>`，建议提前完整备份），并确保满足以下条件：

1. **未加密的明文游戏托管程序集（`Assembly-CSharp.dll` 与 `ChimeLib.NET.dll`）**
   Linux 原生 Mono（`libmonobdwgc-2.0.so`）仅将 `.dll` 作为纯数据加载，不会执行内嵌的 Windows PE 自解密入口代码。请确保 `<GAME_DIR>/Sinmai_Data/Managed/` 下的 **`Assembly-CSharp.dll` 与 `ChimeLib.NET.dll` 均为已解密的明文 IL 版本**（Windows 下未解密的 `ChimeLib.NET.dll` 可自解密运行，因此部分整合包仅处理了 `Assembly-CSharp.dll`；若 Linux 启动后 `Player.log` 报错 `BadImageFormatException: Invalid method header format 0`，说明对应 DLL 仍处于加密状态，可参考 [Momoko-Ayase/Senbei](https://github.com/Momoko-Ayase/Senbei)）。
2. **Unity `2018.4.7f1` Linux Playback Support**
   可直接在安装时传 `--download-unity` 让脚本自动从 Unity 官方 CDN 下载、校验并提取（约 264 MiB，缓存到 `~/.cache/maimai-linux`）；也可手动自备 `Variations/linux64_withgfx_nondevelopment_mono` 目录（包含 `LinuxPlayer`、`Data/Plugins/x86_64/ScreenSelector.so`、`Data/MonoBleedingEdge/x86_64/libmonobdwgc-2.0.so`、`libMonoPosixHelper.so`、`Data/Resources/unity default resources` 等）。
3. **MelonLoader `v0.6.4` ~ `v0.7.x`（包含 `MelonLoader/net35/` 与 `MelonLoader/Dependencies/`）**
   将 `MelonLoader/` 目录放入 `<GAME_DIR>/MelonLoader/`，并将你需要的其他 Mod（如 `AquaMai.dll` 等）放入 `<GAME_DIR>/Mods/`（`libPreLoad.so` 会自动识别 `v0.6.4` 与 `v0.6.5+` / `v0.7.x` 引导接口，直接从 Windows 游戏目录拷过来的 `MelonLoader/` 也可即插即用）。
4. **中文字体（可选但强烈建议）**
   如游戏内缺字，可将 `NotoSansCJK-Regular.ttc` 放到 `<GAME_DIR>/Fonts/NotoSansCJK-Regular.ttc`，由 `libv4l2_filter.so` 自动挂载扫描。

---

## 编译与安装

### 1. 编译本仓库源码

```bash
# 1) 仅编译原生 .so 插件与 dxbc2spv 工具
make

# 2) 同时编译 LinuxQrFix.dll（需指向已含 Sinmai_Data/Managed 和 MelonLoader/net35 的游戏目录）
make GAME_DIR=/path/to/SDGB
```

> 若系统有多个 `dotnet` 路径，可手动指定编译器，例如：`make mod GAME_DIR=/path/to/SDGB DOTNET=/path/to/dotnet`。

### 2. 部署到游戏目录并转译资产

确保 `spirv-cross` 已在 `PATH` 中（或通过环境变量 `SPIRV_CROSS_PATH=/path/to/spirv-cross` 指定），随后执行：

```bash
# 推荐：自动从 Unity 官方 CDN 下载 2018.4.7f1 Linux 运行时并完成部署与 Shader 转译
bash ./scripts/install.sh \
  --download-unity \
  --patch-shaders \
  /path/to/SDGB

# 若已手动准备好本地 Linux Playback Support 目录，可改用 --unity-linux-support 指定路径：
# bash ./scripts/install.sh \
#   --unity-linux-support /path/to/Unity/2018.4.7f1/LinuxSupport/Variations/linux64_withgfx_nondevelopment_mono \
#   --patch-shaders \
#   /path/to/SDGB
```

该脚本会自动完成以下操作：
- 为将被修改的 `unity default resources`、`unity_builtin_extra`、`globalgamemanagers.assets`、`resources.assets` 与 `mono/config` 创建 `.orig` 备份（仅当 `.orig` 尚不存在时）；
- 对官方 `LinuxPlayer` 打上 `-force-glcore` 补丁生成 `<GAME_DIR>/Sinmai.x86_64` 并复制对应 Unity Linux 运行库；
- 安装所有 `lib*.so`、`config/mono_config`、`Mods/LinuxQrFix.dll` 与 `<GAME_DIR>/run_game.sh`（自动赋予可执行权限）；
- 仅在配置文件不存在时初始化 `<GAME_DIR>/net_config.ini`、`coin_config.ini`、`LinuxQrFix.ini` 与 `audio_config.ini`（避免覆盖已有配置）；
- 调用 `tools/patch_game.py` 转译全部游戏着色器。

> 如果此前已经部署过 Unity Linux 运行库和 Shader，后续仅重新编译覆盖插件/Mod 时可直接运行 `bash ./scripts/install.sh /path/to/SDGB`（或 `make install GAME_DIR=/path/to/SDGB`）。

---

## 硬件权限与配置文件说明

所有用户配置文件均统一放置在**游戏根目录** `<GAME_DIR>/` 下，修改后重启游戏生效：

### 1. 机台与触摸/灯板 `udev` 规则（使用外设时）

将 `config/udev/99-maimai-controller.rules` 安装到系统并加入 `dialout` 用户组：

```bash
sudo cp config/udev/99-maimai-controller.rules /etc/udev/rules.d/
sudo usermod -aG dialout "$USER"
sudo udevadm control --reload-rules
sudo udevadm trigger --action=add --subsystem-match=tty --subsystem-match=hidraw
```

规则加载后会创建如下固定设备链接（修改完用户组需重新登录生效）：
- `/dev/ttyUSB_at32`：AT32 (`2e3c:5750`) 复合串口设备（自动绑定 `usbserial_generic`）
- `/dev/ttyUSB_ch340`：CH340 (`1a86:7523`) 串口设备（常见于灯板）
- `/dev/hidraw_maimai`：AT32 (`2e3c:5750`) HID 按键设备

### 2. 硬件端口映射：`<GAME_DIR>/LinuxQrFix.ini`

```ini
[Serial]
# 1P / 2P 触摸屏串口设备（对应游戏内 COM3 / COM4）
Touch1P=/dev/ttyUSB_at32
Touch2P=

# 1P / 2P 灯板串口设备（对应游戏内 COM21 / COM23）
Led1P=/dev/ttyUSB_ch340
Led2P=

[Hid]
# 1P / 2P 手台按键 HID 设备（支持具体路径、auto 或 none）
Hid1P=/dev/hidraw_maimai
Hid2P=
```

- 串口字段留空表示不映射对应 COM 口；如果你的触摸与灯板分别使用了不同芯片或反接，只需互换 `Touch1P` 与 `Led1P` 的设备路径即可。
- `Hid1P`/`Hid2P` 留空或填 `auto` 会自动探测，填 `none` 可禁用内置 HID 轮询。

### 3. 联网与店内联机配置：`<GAME_DIR>/net_config.ini`

主要配置项：
- `server`：ALL.Net 服务器地址、IP:端口或完整 URL
- `protocol`：`auto` / `lite` / `poweron`
- `keychip_id` / `board_id`：替换为你的有效机台号 / 加密狗 ID（支持 `A63E-01EXXXXXXXX` 16 位格式或 11 位短格式）
- `dipsw1`：机台主从身份（对应 `segatools` 的 `[gpio] dipsw1`；`1` = Server 主机，默认；`0` = Client 从机，店内多机联机时从机请设为 `0`，并在游戏测试菜单中将两台机器设为同一编组如 `A`、主机设为基准机/从机设为附属机，同时放行局域网 UDP/TCP `50100~50103` 端口）
- `subnet` / `lan_ip` / `subnet_mask`：局域网网段与网卡 IP 选择（默认 `auto` 会自动跳过 `tun`/`docker`/`virbr` 等虚拟网卡选择真实局域网网卡，离线无网卡时自动回退虚拟局域网环境；也可手动指定网段如 `192.168.1.0`、网卡名或具体 IP）
- `game_id` / `title_ver` / `region_code` / `ssl_verify` / `timeout_sec`

### 4. 投币与机台系统按键配置：`<GAME_DIR>/coin_config.ini`

- `coins`：当前保存币数
- `coins_per_credit`：每点数所需币数
- `coin_key`：投币按键（默认 `5`，仅在游戏窗口聚焦时生效）
- `test_key`：机台 `TEST` 测试键（默认 `9`；游戏中按下进入测试菜单，测试菜单内用于向下移动光标）
- `service_key`：机台 `SERVICE` 服务键（默认 `0`；测试菜单内用于确认选项，正常游戏画面下按一次增加 1 个服务点数 Service Credit）
- 按键字段支持 `0-9`、`A-Z`、`F1-F15`、`Insert`、`Delete`、`Home`、`End`、`PageUp`、`PageDown`、`Space`、`Return`、`Tab`、`Escape`、`ScrollLock`、`Pause`、`Keypad0-9`、`segatools` 风格的 `0x..` 虚拟键码，或填 `None` 禁用
- `free_play`：`true` / `false`
- **游戏测试菜单设置与追加包目录**：机台测试菜单内的各项设置（如机台间通讯、标准设定机/从属机、待机音量、大会模式、触摸灵敏度、营业统计等）由 `libamdaemon_api.so` 自动持久化保存在 `<GAME_DIR>/appdata/<GAME_ID>/record_*.bin` 中（首次无存档且 `dipsw1 = 1` 时默认初始化为标准设定机，单机启动不会卡自检）；追加更新包直接放入 `<GAME_DIR>/option/Axxx` 目录即可自动挂载识别（若追加包含新增 `.ab` 资源包，请对游戏目录重新执行一次 `patch_game.py` 转译新增着色器）。

### 5. 音频输出路由配置：`<GAME_DIR>/audio_config.ini`

游戏内部原本使用 4 组立体声总线（共 8 声道），可通过 `[Devices]` 段将每组独立映射到 PulseAudio / PipeWire 输出设备（`pactl list short sinks` 第二列）：

- `speaker_1p`：1P 头顶扬声器 L/R（默认 `default`）
- `speaker_2p`：2P 头顶扬声器 L/R（默认 `default`）
- `headphone_1p`：1P 耳机孔 L/R（默认 `none`）
- `headphone_2p`：2P 耳机孔 L/R（默认 `none`）

设为 `default`（或留空）使用系统默认设备，设为 `none`（或 `off` / `disabled`）静音该总线；指向同一设备的总线会自动合并为同一条立体声输出流。

---

## 启动与日志排查

在游戏目录执行：

```bash
cd /path/to/SDGB
./run_game.sh
```

`run_game.sh` 会自动探测 `DISPLAY` / `WAYLAND_DISPLAY`，设置 `MONO_PATH`、`LD_LIBRARY_PATH` 与 `LD_PRELOAD=libv4l2_filter.so`，并以：

```text
./Sinmai.x86_64 -force-glcore -screen-fullscreen 0 -screen-width 1080 -screen-height 1920 --melonloader.disablestartscreen
```

启动游戏。常见运行日志路径如下：
- **Unity 引擎与 OpenGL/Shader 日志**：`~/.config/unity3d/sega-interactive/Sinmai/Player.log`
- **标准输出总日志**：`/tmp/sinmai_stdout.log`
- **MelonLoader / Mod 日志**：`<GAME_DIR>/MelonLoader/Latest.log`
- **AMDaemon / 网络 / 二维码 Stub 日志**：`/tmp/amd_stub.log`
- **CriWare 音视频日志**：`/tmp/cri_stub.log`
- **PreLoad 引导日志**：`/tmp/preload_stub.log`
- **原生崩溃堆栈回溯**：`/tmp/crash_backtrace.log`

> **提示**：若使用 `ldd Sinmai_Data/Plugins/x86_64/ScreenSelector.so` 检查到缺少 `libgtk-x11-2.0.so.0`，通常不影响直接通过 `-force-glcore` 参数启动游戏。

---

## 致谢

- **`clHCA` 解码器 (`src/stubs/clHCA.c`, `clhca.h`, `clhca_data.h`)**：感谢 **nyaga** (`Nyagamon/HCADecoder`)、**kode54**、**bnnm** (`VGAudio`) 与 **Youjose** (`CriCodecs`) 的开源贡献。
- **着色器转译工具链**：[libvkd3d-shader](https://gitlab.winehq.org/wine/vkd3d)、[KhronosGroup/SPIRV-Cross](https://github.com/KhronosGroup/SPIRV-Cross)、[UnityPy](https://github.com/K0lb3/UnityPy)。
- **Mod 加载框架**：[LavaGang/MelonLoader](https://github.com/LavaGang/MelonLoader)。

---

## 开源许可证 (License)

本项目依据 **GNU Lesser General Public License v2.1 (LGPL-2.1)** 开源发布，完整许可证文本见 [LICENSE](LICENSE)。
