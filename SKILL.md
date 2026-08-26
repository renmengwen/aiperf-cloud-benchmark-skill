---
name: aiperf-cloud-benchmark
description: Install and initialize an isolated AIPerf runtime, then run controlled benchmarks against OpenAI-compatible cloud APIs and generate a Chinese Markdown report. Use for setup, repair, test, benchmark, comparison, or load-test requests; do not use for deploying the model server itself.
---

# AIPerf Cloud Benchmark

Use the bundled runner to keep credentials out of configuration files and to produce a consistent report.

## Installation and initialization

When the user asks to install, initialize, set up, repair, or prepare this skill, perform the complete user-scoped bootstrap instead of only copying the skill directory or reporting missing prerequisites. Read [references/bootstrap.md](references/bootstrap.md), run its platform entrypoint, and continue through ordinary downloads without asking routine questions. Initialization is complete only when the bootstrap prints `INITIALIZATION=PASS` after all three offline endpoint cases pass.

This bootstrap mode does not need a model, base URL, API key, or cloud-cost confirmation and must not send cloud traffic. Resolve scripts relative to this `SKILL.md`; never assume a Codex-specific path or product. A harness-local install request authorizes normal downloads into the isolated user runtime, but does not override that harness's execution, network, or elevation policy.

## Required inputs

Collect these values, using the defaults below when the user leaves an ordinary test condition unspecified:

- model ID and base URL;
- API key or a local secret source;
- endpoint type (`chat` by default; also support `responses` and `messages`) and optional non-standard endpoint path;
- requests `20`, concurrency `1`, ISL `256`, OSL `64`, streaming enabled;
- tokenizer (`builtin` by default), request timeout `120s`;
- optional compatibility choices: legacy `max_tokens`, server token counts, and extra AIPerf arguments.

Ask only for missing values that cannot be inferred. State that cloud tests incur provider charges before the first request.

## User input template

When the user asks how to invoke this skill, or when a new Codex task needs all available inputs, provide the following copyable form. Blank optional fields mean "use the documented default". Do not require the user to repeat values already supplied, and ask only for required values that remain unknown.

```text
使用 $aiperf-cloud-benchmark 测试下面的 OpenAI 兼容云模型，并生成中文 Markdown 报告。

【必填：测试对象】
模型: <云服务控制台中的精确模型 ID>
基础地址: <OpenAI 兼容 Base URL，例如 https://api.example.com/v1>
API 密钥: <允许明文填写，但聊天记录可能保留它，测试后必须立即旋转或吊销>

【接口条件】
接口类型: 对话
接口路径: <留空表示使用接口类型的默认路径；常见值为 /chat/completions、/responses、/messages，是否包含 /v1 取决于基础地址>
流式输出: 是
使用旧版最大令牌参数: 否
使用服务端令牌统计: 否

【冒烟测试】
执行冒烟测试: 是
冒烟请求数: 2
冒烟并发数: 1
冒烟输入序列长度: 64
冒烟输出序列长度: 16

【正式测试负载】
正式请求数: 20
正式并发数: 1
输入序列长度: 256
输出序列长度: 64
分词器: 内置
单请求超时秒数: 120
进程总超时秒数: 900

【可选测试条件】
请求速率: <留空表示使用并发模式；如需指定速率，写入“其他 AIPerf 参数”>
测试持续秒数: <留空表示按请求数结束；如需按时长结束，写入“其他 AIPerf 参数”>
预热请求数: <留空表示不单独预热；如需预热，写入“其他 AIPerf 参数”>
额外输入参数: <例如 temperature=0、top_p=1；留空表示不添加，按目标接口和 AIPerf 支持方式填写>
其他 AIPerf 参数: <其他非凭据 AIPerf profile 参数；留空即可>

【运行环境与密钥来源，可选】
密钥来源: 聊天明文
密钥环境变量名: <密钥来源为“环境变量”时填写，默认 CLOUD_MODEL_API_KEY>
密钥文件: <密钥来源为“本地文件”时填写绝对路径>
AIPerf 项目目录: <留空表示自动查找；需要时填写绝对路径>
AIPerf 执行程序: <留空表示自动查找；需要时填写绝对路径>

【输出与报告】
输出目录: <留空表示当前任务的 outputs/cloud-benchmarks>
运行名称: <留空表示按模型和时间戳自动命名>
报告语言: 中文
报告格式: Markdown
与历史结果对比: 否
历史报告: <“与历史结果对比”为“是”时填写旧报告或旧产物目录>

【执行要求】
冒烟成功后执行正式测试: 是
冒烟失败时停止: 是
允许一次兼容性重试: 是
确认可能产生云端费用: 是
```

Treat `模型` and `基础地址` as mandatory. Require exactly one usable credential route unless the endpoint genuinely needs no authentication: `API 密钥` pasted in chat, `密钥环境变量名`, `密钥文件`, or `密钥来源: 无鉴权`. Interpret `密钥来源: 聊天明文` as runner source `prompt` plus origin `plaintext-chat`; never translate it into a command-line secret.

Map the Chinese form to runner inputs: `模型` to `--model`, `基础地址` to `--base-url`, `接口类型: 对话` to `--endpoint-type chat`, `接口类型: Responses` to `--endpoint-type responses`, `接口类型: Messages` to `--endpoint-type messages`, `接口路径` to `--endpoint-path`, `流式输出` to the streaming switch, `正式请求数/正式并发数/输入序列长度/输出序列长度` to `--requests/--concurrency/--isl/--osl`, `分词器: 内置` to `--tokenizer builtin`, and the two timeout fields to their corresponding timeout switches. Map Chinese `是/否` to booleans. Recognize the credential-source values `聊天明文`, `环境变量`, `本地文件`, and `无鉴权` as runner sources `prompt`, `env`, `file`, and `none` respectively.

Join the base URL and endpoint path exactly once. For example, base URL `https://host/v1` uses `/chat/completions`, `/responses`, or `/messages`; base URL `https://host` commonly uses `/v1/chat/completions`, `/v1/responses`, or `/v1/messages`. Do not silently duplicate `/v1`.

`请求速率`, `测试持续秒数`, `预热请求数`, and `额外输入参数` are descriptive convenience fields rather than direct runner switches. Before use, map them to flags supported by the installed AIPerf version and place only the resulting non-secret flags in `其他 AIPerf 参数`. If the installed version does not support a requested condition, report that clearly instead of silently ignoring it.

The following are runner-managed and must not be accepted through `其他 AIPerf 参数`: `--api-key`, `--header`, `--config`, `--artifact-dir`, `--ui`, GPU telemetry switches, server-metrics switches, and AIPerf's `--record-processor-service-count`. The runner exposes `--record-processors` separately and defaults it to `1`.

## API key handling

Accept an API key pasted in chat when the user chooses that route. Before using it, explicitly warn that chat history may retain the plaintext key and that the user must rotate or revoke it immediately after the benchmark. Do not quote, repeat, summarize, log, or place the key in a command argument, report, config, filename, or final response.

For a pasted key, run `scripts/run_benchmark.py` with `--api-key-source prompt --api-key-origin plaintext-chat` in a TTY and provide the key only to its hidden prompt. The runner injects it into the child environment through a temporary config placeholder. For an environment variable or file, use the corresponding source. Never inspect or print the resolved secret.

After every run that used a plaintext-chat key, end the user-facing response with a prominent instruction to rotate or revoke that key now, even when the benchmark fails.

## Execution workflow

1. Resolve AIPerf from `--aiperf-project`, `AIPERF_PROJECT_DIR`, the shared bootstrapped runtime, the current workspace, or `PATH`. The runner contains no user-specific hard-coded AIPerf path. If unavailable during a benchmark request, run the portable bootstrap automatically; a request to use the skill authorizes its ordinary user-scoped prerequisites. Stop only when the harness blocks network/process access or a system-level prerequisite would require additional authority.
2. Before the first paid request in a new or changed AIPerf environment, run `scripts/self_test.py` with the same `--aiperf-project` selection. It starts a standard-library localhost server and must report `chat: PASS`, `responses: PASS`, and `messages: PASS`. This test sends no cloud traffic and uses no credentials. Stop if any case fails.
3. Unless the user opts out, run a cloud smoke test first: 2 requests, concurrency 1, ISL at most 64, OSL at most 16. Use a separate `smoke` artifact directory.
4. Treat smoke as passed only when the runner exits `0` and `run-metadata.json` contains `artifact_validation.valid: true`. This requires a valid summary JSON, the expected request count, zero request error rate, and at least the expected number of JSONL records. A provider-side call log alone is not sufficient to pass the AIPerf smoke gate.
5. Stop before the full run if smoke fails. Make at most one compatibility retry when the response clearly calls for either `--legacy-max-tokens` or disabling server token counts/streaming. Do not retry AIPerf internal service failures against the paid endpoint.
6. Run the requested benchmark only after smoke passes. Use a new timestamped artifact directory; never overwrite an existing run. Unless the user selects another location, put user-facing runs under the current task's `outputs/cloud-benchmarks` directory rather than a temporary `work` directory.
7. Keep `--ui none`, local GPU telemetry off, and server Prometheus metrics off for ordinary cloud API tests. This does not disable AIPerf's final metrics.
8. Generate `aiperf-cloud-report.md` with `scripts/generate_report.py` even for an incomplete or failed run. Inspect the report, `run-metadata.json`, and the sanitized runner log before presenting conclusions.

The runner explicitly sets `runtime.recordProcessors` (default `1`). Keep it nonzero: AIPerf 0.13.0 otherwise starts record processors after the one-shot dataset-configured PUB/SUB notification on local multiprocessing runs, especially on Windows. A late record processor can receive inference records on its PULL socket while permanently missing dataset configuration, then fail after 300 seconds. Increasing the timeout does not fix that race. The runner also terminates promptly if this known fatal message reappears instead of waiting for the full process timeout.

Use one run at a time. If an earlier AIPerf process is still active, wait for it or ask the user whether to terminate that exact process; do not kill unrelated Python processes.

## Runner examples

Environment-variable secret source:

```powershell
python scripts/run_benchmark.py --model MODEL --base-url https://provider.example/api --api-key-source env --api-key-env CLOUD_API_KEY --requests 20 --concurrency 2 --isl 256 --osl 64 --output-root OUTPUTS
```

Pasted-chat secret source (requires a TTY so the prompt is not echoed):

```powershell
python scripts/run_benchmark.py --model MODEL --base-url https://provider.example/api --api-key-source prompt --api-key-origin plaintext-chat --requests 20 --concurrency 2 --isl 256 --osl 64 --output-root OUTPUTS
```

Offline environment self-test (run before the first cloud request for a new AIPerf installation or version):

```powershell
python scripts/self_test.py --aiperf-project C:\path\to\aiperf
```

The runner prints `ARTIFACT_DIR=...` and `REPORT_PATH=...`. Link the report in the final response. Summarize the actual request count, error rate, TTFT, ITL, request latency, throughput, and any limitations. Do not call a 2-request smoke test statistically representative.

## Interpretation boundaries

- Cloud results are end-to-end measurements from this machine and include network, provider queueing, and model execution.
- `builtin` token counts can differ from provider billing. Prefer `--use-server-token-count` only when the endpoint supports streaming usage fields.
- A successful smoke test proves connectivity and compatibility, not capacity.
- Treat HTTP 401/403 as credential or authorization failures, 404 as URL/model/path mismatch, 429 as quota/rate limiting, and 5xx as provider-side failure unless evidence says otherwise.
- Do not claim a provider/model comparison is fair unless workload, region, endpoint mode, tokenizer source, and concurrency are held constant.
