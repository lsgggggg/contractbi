# Configure Live mode

Live mode sends the question text and your role's authorized logical metric
and dimension names and IDs to the configured model provider. Source records,
physical table names and SQL stay local. Use `contractbi demo` for offline
scenarios with no model requests.

Create a private runtime directory, generate the config, and read the API key
into the shell environment. The configuration contains only the key reference.

```sh
install -d -m 700 "$PWD/contractbi-live-data"
contractbi init-config --mode live --data-dir "$PWD/contractbi-live-data" \
  --output "$PWD/contractbi-live.json" --base-url https://api.openai.com/v1 --model gpt-5.4-mini
IFS= read -r -s OPENBI_MODEL_KEY_PRIMARY
export OPENBI_MODEL_KEY_PRIMARY
contractbi up --config "$PWD/contractbi-live.json" --mode live --detach
unset OPENBI_MODEL_KEY_PRIMARY
curl --noproxy '*' --fail http://127.0.0.1:18080/health/ready
```

Alternatively, copy `live.example.json`, replace both placeholder paths, and
use the same `up` command. `/health/ready` and the workbench show Live mode
when the configured provider's key is present. In the workbench, connect
to an authorized workspace and use the **Natural language** tab with
provider ID `primary`. See the runtime bootstrap instructions for connecting
the local owner.

| Provider | HTTPS base URL | Example model |
| --- | --- | --- |
| [OpenAI](https://developers.openai.com/api/reference/resources/chat) | `https://api.openai.com/v1` | `gpt-5.4-mini` |
| [DeepSeek](https://api-docs.deepseek.com/) | `https://api.deepseek.com` | `deepseek-flash` |
| [Alibaba Cloud Model Studio](https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope.md) | `https://dashscope-us.aliyuncs.com/compatible-mode/v1` (Virginia) | `qwen-plus` |

Use your provider's chat-completions-compatible model and regional endpoint.
ContractBI appends `/chat/completions`, validates TLS and sends the key via a
Bearer header. For a different `--secret-ref`, export `OPENBI_MODEL_KEY_<REF>`
with the reference in uppercase. For an offline production workspace, generate
the configuration with `init-config --mode offline`.

```sh
contractbi stop --data-dir "$PWD/contractbi-live-data"
```
