# 开发指南

## 目录

| 目录 / 文件 | 用途 |
| --- | --- |
| `aisland/core/` | 配置、运行目录、OLED 策略与连接设置 |
| `aisland/services/` | 天气、通知、媒体、系统控制等后台服务 |
| `aisland/ui/` | 岛窗口、毛玻璃、动画、主题与各功能页面 |
| `aisland/live/` | 音频、识别、字幕与翻译流水线 |
| `aisland/learn/` | 词典、生词本、查词与 Anki |
| `tests/` | 独立逻辑与隔离 Qt 子进程检查 |
| `scripts/` | 模型下载、打包验证、源码导出等工具 |
| `installer/` | Inno Setup 安装器与启动引导程序 |
| `assets/` | 程序图标 |
| `config.example.json` | 不含密钥的配置模板 |

## 运行检查

在 Windows PowerShell 中先创建临时输出目录，再执行：

```powershell
New-Item -ItemType Directory -Force build | Out-Null
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
```

Qt 界面检查大多在独立子进程中运行，使用隔离配置和离屏平台。未安装 Inno Setup 时，原生安装器集成检查会跳过；目录联接等检查可能受 Windows 权限限制。

显式离线自检：

```powershell
$env:AISLAND_USER_HOME = Join-Path $PWD 'build\self-test-state'
.\.venv\Scripts\python.exe run.pyw --self-test build\self-test.json --skip-model-load
Remove-Item Env:AISLAND_USER_HOME
```

去掉 `--skip-model-load` 可验证本地识别模型。自检不启用真实网络、桌面或音频采集；原生背景取景测试需另行使用可控的测试面板验证。

## 提交与发布

- 改动应保持每屏主题、配置、窗口和后台服务的生命周期一致。
- 增加有实际行为意义的检查；界面调用放到隔离 Qt 子进程，避免影响其他用例。
- 不提交 `config.json`、`data/`、`.env`、个人密钥、运行日志、桌面截图或私人安装包。
- 大型识别模型、词典、虚拟环境和安装器不进入 Git；模型按需下载。
- 公开构建使用默认参数或 `-WithoutPersonalDefaults`。个人连接只能用于显式选择的自用构建。
- 实际测试与跳过项目应如实记录，不把配置检查当成真实联网或音频识别测试。

可生成一份用于新仓库的干净源码副本：

```powershell
.\.venv\Scripts\python.exe scripts\prepare_public_source.py
```

输出在本项目的 `build/github-public/` 下。工具按白名单收集文件，检查已知本地密钥和常见令牌格式，保留原项目和本地 Git 历史。源码副本不携带历史提交，避免旧开发记录和本地个人信息进入新仓库。

`tests/fixtures/imap_self_signed.pem` 包含仅用于回环 IMAP TLS 测试的自签名证书与测试私钥，不是生产证书或实际服务凭据；该固定夹具用于验证客户端拒绝不可信证书。
