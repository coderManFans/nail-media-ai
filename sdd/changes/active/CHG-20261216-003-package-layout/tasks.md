# 任务
- [x] P1 建立分包映射并迁移 62 个模块（含 api → api/application.py）
- [x] P2 全仓改写导入（nail_media、tests、scripts、docs、workflows）
- [x] P3 更新 `sdd/specs/index.json` 与规格中的源码路径（25 条）
- [x] P4 新增 `tests/test_package_layout.py`：分层/无散落模块/无循环/依赖白名单
- [x] P5 验证：83 个模块可导入、OpenAPI 一致、286 用例通过、validator errors 0
- [x] P6 api 层按域拆分：`api/application.py`（组合根）+ `api/context.py` + `api/schemas.py` +
      `api/routers/{jobs,review,collection,dictionary,assets,search}.py`
