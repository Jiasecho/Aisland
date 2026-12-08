<p align="center">
  <img src="assets/aisland.png" width="112" alt="Aisland 图标">
</p>

# Aisland

Windows 桌面灵动岛：把通知、音乐、天气、系统控制与实时字幕收进屏幕边缘的一座小岛。

当前源码版本：**2.0.6**。使用 Python 与 PySide6，支持 Windows 10 / 11。开发验证环境为 Windows x64、Python 3.14；安装脚本会检查 Python 3.10 或以上版本，其他 Python 版本请以依赖安装结果为准。

## 功能

- 多屏独立窗口：每屏保存停靠位置，展开、拖动、收起与跨屏显示。
- 全屏与最大化应用：对应屏幕的岛平时完全隐藏，鼠标移到原停靠位置时唤出并展开，移开后隐藏；应用还原、最小化或关闭后恢复原展开设置。
- 毛玻璃与主题：自动明暗、莫兰迪背景色跟随、深浅色和其他预设主题。
- OLED 保护：每屏独立设置轻微位移、闲置弱化、长期闲置隐藏。
- 通知与 AI 状态：通知聚合、任务提醒，以及已支持客户端的额度/余额显示。
- 音乐与歌词：系统媒体控制、网易云播放状态、本地内嵌歌词和可选在线歌词。
- 天气与行情：和风天气 API v1、多城市及自选行情；兼容原有天气来源。
- 系统工具：音量、亮度、网络、蓝牙、Clash、剪贴板与翻译。
- 实时字幕与学习：本地语音识别、可选在线翻译、查词、生词本和 Anki 导出。

部分系统控制取决于硬件、驱动和相关应用支持；联网功能需要用户自己的服务配置。

## 从源码运行

1. 安装 Windows x64 的 Python。
2. 克隆仓库并运行 `setup.bat`。它会创建 `.venv` 并安装依赖；官方源失败时会尝试清华镜像。
3. 双击 `aisland.vbs` 启动；调试时可在 PowerShell 中运行：

```powershell
git clone https://github.com/Jiasecho/Aisland.git
cd Aisland
.\setup.bat
.\.venv\Scripts\python.exe run.pyw
```

源码版的个人配置保存在项目根目录 `config.json`，历史记录等保存在 `data/`。安装版使用 `%LOCALAPPDATA%\Aisland`。这些文件不属于仓库内容。

可从 `config.example.json` 复制创建 `config.json`，再通过岛内设置调整。仓库中的示例不含可用密钥。

### 实时字幕模型（可选）

不使用实时字幕时无需下载识别模型。需要时运行：

```powershell
.\.venv\Scripts\python.exe scripts\download_models.py
```

模型下载到 `models/`，不随源码分发。脚本包含 Parakeet 日语识别、SenseVoice 多语言识别与 Silero VAD 的下载逻辑。语音识别在本机运行；启用字幕翻译后，待翻译文本会发送到所配置的翻译接口。

### 国内天气与翻译

默认使用和风天气。需要在和风控制台获取自己的 **API Host 专属域名**与 **API Key**，填写 `weather.qweather_api_host` 和 `weather.qweather_api_key`。凭据 ID 不能代替 API Host。密钥通过 `X-QW-Api-Key` 请求头发送，不进入查询 URL。

实况、24 小时预报、包含今天在内的 5 天预报及城市搜索均使用同一专属域名。城市已有 `lat`、`lon` 时直接按坐标查询；没有坐标时使用和风城市搜索。和风模式不调用其他天气源，也不自动使用国外预报补充。预报权限不足或暂时失败时保留有效实况，并显示提示。

仍兼容彩云天气：把 `weather.provider` 设为 `caiyun`，填写自己的 AppKey 与 AppSecret，或 Token。其他天气源按程序已有配置方式选择。

官方接入说明：[API Host](https://dev.qweather.com/docs/configuration/api-host/)、[身份认证](https://dev.qweather.com/docs/configuration/authentication/)。仓库配置模板始终留空个人凭据。

翻译使用 `translate.api_key`、`translate.base_url` 和 `translate.model`。示例默认接口为 DeepSeek，也可按程序支持的接口格式配置其他服务。

邮件、AI 余额、歌词等功能的连接与本地数据说明见 [隐私与数据](docs/PRIVACY.md)。

## 快捷键与设置

| 操作 | 默认快捷键 |
| --- | --- |
| 显示 / 隐藏岛 | `Ctrl+Alt+I` |
| 翻译 | `Ctrl+Alt+J` |
| 剪贴板 | `Ctrl+Alt+V` |

展开后的设置页、托盘和右键菜单提供主题、展开方式、鼠标穿透、参与截图及 OLED 保护等入口。莫兰迪以岛身后的背景区域取色，静止时通常约一秒响应；明暗切换保留防抖时间。

每块屏幕独立检测可见的全屏或最大化应用，包括未激活但仍显示在另一屏的应用。检测期间临时覆盖“常驻展开”，鼠标未到原停靠热区时连小胶囊也隐藏；上、下、左、右停靠均可唤出。移开后按原延迟收起并隐藏，不修改保存的偏好。“一直收起”和鼠标穿透仍按用户设置执行；字幕与通知继续更新，但不会自动唤出。OLED 隐藏唤醒、拖动、弹出菜单及显式热键操作保持可用。

## 构建安装包

先运行 `setup.bat`，安装 `requirements-build.txt` 中的构建依赖，并准备 Inno Setup 编译器。默认编译器路径为 `.build-tools\InnoSetup\ISCC.exe`，也可用 `-Compiler` 指定。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build.ps1 -FullOnly -KeepPreviousReleases
```

**默认构建为可公开分发版本，不内置个人翻译或天气密钥。** `-WithoutPersonalDefaults` 仍可显式指定公开构建。

`-IncludePersonalDefaults` 仅用于明确需要内置个人翻译连接的自用构建；`-IncludeWeatherDefaults` 还会加入自用天气连接。这两种自用产物不可上传公开仓库或公开 Releases。

发布默认输出 ZIP；完整解压到普通用户目录后运行安装器。若选择 `-DirectExe`，脚本会检查实际 Windows 完整性标签，低完整性 EXE 不能作为可直接运行的发布文件。

安装器若由低完整性或 AppContainer 环境启动，会禁用安装完成后的自动启动；请从开始菜单或桌面快捷方式打开已安装程序。程序自身也会在用户数据目录不可访问时给出提示并记录诊断日志。

升级时可以保持 Aisland 运行并直接打开安装包；安装向导通过 Windows Restart Manager 请求程序正常退出，再替换文件。完成页默认勾选重新启动原先运行的程序；未运行程序的全新安装仍不默认启动。退出失败会停止安装；安装过程不强制结束进程，受限启动仍不自动重开。卸载仍需先退出。

增量升级包仅适用于文件校验完全匹配的指定旧版本；其他版本或文件已变动时使用完整安装包。私有构建的增量基线保存在 `build/private-manifests/`，不会与公开构建混用；自用升级包同样不能公开分发。

显式自用天气构建可额外使用 `-ReplaceWeatherProvider caiyun`，让旧彩云配置切换到构建时指定的和风连接。用户禁用内置连接时仍不迁移；公开构建不包含此迁移资源。

源码仓库不包含安装器、识别模型、虚拟环境或构建工具。更新记录见 [CHANGELOG.md](CHANGELOG.md)。

## 开发与验证

项目结构、测试命令及提交约定见 [CONTRIBUTING.md](CONTRIBUTING.md)。

验证包含源码检查、独立程序离线自检、双屏七页启动、旧天气配置迁移、五天请求及界面传输，以及 Qt 后台程序响应安装器会话结束消息的保存与退出检查。Restart Manager 原生整链检查在 Windows 禁止创建会话时明确跳过；具体结果受本机硬件、权限及依赖环境影响。

## 许可证与致谢

项目采用 [MIT License](LICENSE)。实时字幕相关代码保留 [YishengTranslator 的 MIT 许可](aisland/live/LICENSE-YishengTranslator.txt)。第三方库、识别模型、词典和在线服务分别遵循其各自的许可与使用条款。
