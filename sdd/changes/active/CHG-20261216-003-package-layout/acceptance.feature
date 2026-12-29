# language: zh-CN
功能: nail_media 包结构按职责与领域重组
  纯结构调整，不改变任何对外行为。

  场景: 顶层包只保留职责分层
    假如 查看 nail_media 目录
    那么 只存在 api、task、service、repository、tool、model、common 七个包
    并且 根目录不再有业务模块，只保留 __init__.py 与 __main__.py

  场景: 外部接口与命令保持可用
    假如 使用 uvicorn 加载 nail_media.api:app
    那么 应用可以正常创建
    并且 OpenAPI 契约与重组前逐字节一致

  场景: 现有测试全部通过
    假如 运行全量 pytest
    那么 286 个既有用例与新结构测试全部通过
