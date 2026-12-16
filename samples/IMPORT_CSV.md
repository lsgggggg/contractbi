# Import a CSV into a fresh workspace

The [CLI integration example](../tests/integration/runtime/test_parcel_cli.py)
starts a private instance, registers this pack's CSV, manifest and catalog, then
inspects and confirms the draft, publishes the policy and catalog, and runs a
structured query. From the source checkout with development dependencies
installed, run the complete example with:

```sh
uv run pytest -q tests/integration/runtime/test_parcel_cli.py::test_cli_import_parcel_csv
```

For your own file, copy this pack, then update the CSV path and SHA-256, column
types, primary key, metric definitions and policy in the copied manifest and
catalog. Register the files under a resource root declared at startup. The
initial draft lets you check the bindings, units and aggregation before
publishing. The sample's four rows contain 17 parcels across two depots.

This synthetic pack is distributed under Apache-2.0. See
[attribution](parcel-demo/attribution/source.json).

## 导入自己的 CSV

[CLI 端到端示例](../tests/integration/runtime/test_parcel_cli.py)启动私有实例，注册 CSV、清单与目录，检查并确认草稿，发布策略与目录，最后验证 4 行记录的配送件数合计为 17。在安装好开发依赖的源码目录运行：

```sh
uv run pytest -q tests/integration/runtime/test_parcel_cli.py::test_cli_import_parcel_csv
```

导入自己的 CSV 时，复制本样例，在副本中更新文件路径及 SHA-256、列类型、主键、指标定义与授权策略。将文件放在启动配置允许的资源目录下，再沿示例完成注册、导入、检查、确认和发布。合成数据授权见[来源说明](parcel-demo/attribution/source.json)。
