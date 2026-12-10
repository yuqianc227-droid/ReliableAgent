# ReliableAgent — Lesson 01

一个用于学习大模型 API 的最小实验：使用 OpenAI Python SDK 的 Chat Completions 接口访问 DeepSeek，并把每次实际请求的结果追加到本地 JSONL 文件。

## 环境与运行（PowerShell）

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

