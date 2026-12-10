# ReliableAgent — V0.2.1

一个用于学习大模型 API 的最小实验：使用 OpenAI Python SDK 的 Chat Completions 接口访问 DeepSeek，并把每次实际请求的结果追加到本地 JSONL 文件。

## Lesson 01 环境与运行（PowerShell）

推荐使用 Conda 和 Python 3.12，以及有权使用的 DeepSeek API Key。首次在项目根目录运行（已有 `reliable-agent` 环境时跳过 `conda create`）：

```powershell
conda create -n reliable-agent python=3.12 pip
conda activate reliable-agent
python --version
python -m pip install -r requirements.txt
$env:DEEPSEEK_API_KEY = "在此填写你自己的密钥"
python experiments/lesson01_api.py
```

后续打开终端时，只需执行 `conda activate reliable-agent`，并重新设置当前终端的 API Key 环境变量。若 PowerShell 提示无法使用 `conda activate`，可以在 Conda 可用的终端运行 `conda init powershell`，关闭并重新打开 PowerShell。

也可以配置自定义输入、输出上限和模型：

```powershell
python experiments/lesson01_api.py --user "退货需要满足什么条件？" --max-tokens 128 --model deepseek-flash
```
`.env.example` 只展示变量名称；程序直接读取环境变量，不会自动加载 `.env`。请勿将真实密钥写入文件或分享终端历史。模型默认值按课程要求设置为 `deepseek-flash`；能否调用取决于服务端当前提供的模型和账户权限，可通过 `--model` 修改。

## 结果与限制

请求使用 60 秒超时、不自动重试、非流式输出并显式关闭思考模式。终端显示 SDK 返回的完整响应结构；结果追加到 `results/lesson01_api.jsonl`。记录包含 UTC 时间、请求参数、输入、输出、响应标识、结束原因、耗时、状态及服务端返回的完整 usage 字段（包括可能存在的缓存 Token 字段）。失败记录只包含错误类型和耗时，不伪造输出；缺少密钥时不会发起请求，也不会创建实验记录。

实验记录包含输入和模型输出，请避免输入敏感信息；记录文件已被 Git 忽略。JSONL 文件不会自动轮转，终端可能显示服务端响应中的内容。

## Lesson 02 多轮对话与会话实验

进入项目目录，激活 `reliable-agent` 并按上文配置 `DEEPSEEK_API_KEY`。以下命令会向 DeepSeek 发送真实请求，默认使用 `deepseek-flash`，输出预算为 512 Token。

```powershell
python experiments/lesson02_chat.py --model deepseek-flash --max-tokens 512
```

输入普通文本开始对话。`/switch SESSION_ID` 切换或创建会话，`/usage` 查看当前会话用量，`/clear` 重置当前会话的历史和累计用量，`/exit` 退出。会话随进程退出而结束，请求记录保留在 `results/lesson02_chat.jsonl`。

```powershell
python experiments/lesson02_context.py --experiment E06 --max-tokens 512
python experiments/lesson02_context.py --experiment E07 --max-tokens 512
python experiments/lesson02_context.py --experiment E08 --max-tokens 512
```

- E06 对 3 个虚构订单分别测试无历史和全历史，交替调整配对顺序，共 6 次请求。使用订单号匹配和精确 `UNKNOWN` 匹配评估结果。
- E07 使用固定轨迹测试 0 到 4 轮历史，共 5 次请求。每次记录服务端返回的用量及本次运行的累计已知用量。固定历史不计作额外请求。
- E08 让两个会话在同一个客户端上交替写入和查询订单号，共 4 次请求。写入检查消息隔离和提交，查询还检查自己的订单号是否出现在输出中。写入未提交时，后续查询会如实记录缺少历史。

实验记录追加到 `results/lesson02_context.jsonl`，按 `run_id` 区分运行。`status` 表示 API 请求状态，`context_committed` 表示是否追加了 User/Assistant 轮次，`evaluation` 保存实验判断。只有 `finish_reason=stop` 且回答含非空白文本才提交。失败、截断、空响应仍留有请求记录。已返回的用量始终纳入累计，每项分别列出 `known_sum` 和 `unknown_requests`，全部未知时 `known_sum` 为 `null`。真实日志带 `request_source=api`，离线测试仅使用内存或临时文件。

当前每次请求发送完整历史，长会话可能增加费用、延迟，或达到服务端的上下文上限。订单号匹配只衡量这些固定样本的召回。请求记录包含输入和输出，请勿在对话中输入敏感数据。

```powershell
python -m unittest discover -s tests -v
python -m compileall -q src experiments tests learn
```



