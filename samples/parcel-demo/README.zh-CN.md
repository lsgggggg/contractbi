全新合成 tiny 数据包，名称虚构。导入只生成候选快照和草稿；管理员核对完整合同、数据单位与覆盖证据及草稿 hash，确认后仍须显式发布并传入 base。样例脚本不会被执行。

能源共 15 行，配送共 4 行。其他能源域以及 standard/stress 仍为 planned。公开许可证待用户决定。

指标名称由 `semantic/catalog.json`（contract CatalogRelease 草稿 DTO）显式配置：m_parcels＝配送件数；m_receipts＝记录数。该配置独立于冻结的 pack 清单，由管理员显式提供；导入后保存为不可变 definition 证据，人工确认和发布前须核对名称。配送件数为件数流量，记录数为行数；沿日期与实体按各自合同求和/计数。
