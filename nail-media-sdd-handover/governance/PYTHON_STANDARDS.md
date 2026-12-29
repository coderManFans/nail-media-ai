# Python规范
PEP8、snake_case、类 PascalCase；行宽建议100；公共函数参数/返回类型明确，Pydantic 用于外部契约，dataclass/Enum 用于内部值对象。禁止用任意 dict 代替稳定领域契约，但原始 JSON 边界允许经校验转换。异常按输入错误、冲突、依赖失败、内部错误分类；保留异常链。日志使用 logging 参数化，禁止记录 token、完整 URL 查询、模型原始响应。资源用 context manager；SQLite 参数绑定，事务由应用服务或工作单元控制，不在 repository 隐式提交跨表事务。生产锁、取消状态、幂等键保持原语义。外部网络/模型/子进程通过可注入适配器，测试默认离线。
