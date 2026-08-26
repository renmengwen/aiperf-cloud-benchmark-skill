# AIPerf Cloud Benchmark Skill

一个可自举、跨 harness 的 AIPerf 云模型压测 skill。它可以自动准备用户级隔离运行时，测试 OpenAI 兼容云 API，并生成中文 Markdown 性能报告。

## 安装与初始化

把仓库放入你的 agent/harness 的 skill 搜索目录，或让 agent 从本地路径加载，然后说：

```text
安装并初始化 aiperf-cloud-benchmark skill
```

skill 会自动检测并准备 `uv`、Python 3.11、AIPerf 和相关依赖，然后运行 `chat`、`responses`、`messages` 三类接口的离线自测。初始化不会调用云端接口，也不需要 API Key。

也可以直接运行平台入口：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/bootstrap.ps1
```

```sh
sh scripts/bootstrap.sh
```

或在已有 Python 的环境中运行：

```sh
python scripts/bootstrap.py
```

成功结果必须包含：

```text
chat: PASS
responses: PASS
messages: PASS
INITIALIZATION=PASS
```

## 云端测试

初始化完成后，调用 `$aiperf-cloud-benchmark`，提供模型 ID、OpenAI 兼容 Base URL 和一种明确的凭据来源。skill 默认先运行小规模冒烟测试，通过后才执行正式测试，并生成中文 Markdown 报告。

完整工作流、输入模板、密钥处理规则和兼容性边界请参阅 [SKILL.md](SKILL.md)。

## 支持的平台

- Windows x64 / ARM64
- Linux x64 / ARM64
- macOS Intel / Apple Silicon

宿主 harness 需要允许执行本地命令、写入当前用户目录并访问 HTTPS。skill 不会绕过宿主的权限、安全或网络策略。

