# 计划：小程序端智能检索（自然语言搜作品）

## 目标
把小程序首页搜索从「整串 indexOf」升级为本地智能检索：用户输入「最新款猫眼美甲」这类自然语言，能按相关度搜到作品。数据随动态清单（works.json）自动更新，删图下架后同步搜不到，全程无需提审。

## 非目标
- 不做云端语义/向量检索（个人主体小程序不适合自建检索 API，且要配合法域名）
- 不做真实设备交互验收（由静态契约测试守护源码分支）
- 不改工作台运行时代码（工作台只加静态契约测试）
- 不改评分/收藏/互动数据

## 采用方案
1. **纯函数模块** `utils/search.js`（小程序 utils，CommonJS，可被 node require 测试）：
   - `tokenize(query)`：中文按 2-4 字滑窗切词 + 词典最大匹配，去掉停用/通用词（美甲、最新款、款式、好看、推荐等）。
   - `expandSynonyms(terms)`：同义词表扩展（如 显白→白皙/提亮，猫眼→猫眼石，婚甲→新娘/婚礼，通勤→上班 等）。
   - `scoreWork(work, terms)`：对标签/标题/分类/描述加权求和（标签 8、分类 6、标题 4、描述 1），同义词命中按 0.6 折算。
   - `smartSearch(works, query)`：空查询/纯通用词返回全部；否则按命中词数分层（全命中优先），层内按 score 降序，返回带 `_score` 的排序列表。
2. **接入** `pages/index/index.js`：`applyFilters()` 用 `smartSearch` 替换原 indexOf 过滤，再叠加分类/排序。
3. **首页热门词** `index.wxml/js/wxss`：搜索框下加热门词快捷 chip（猫眼、显白、法式、通勤、碎钻……），点击填入查询并检索。
4. **工作台静态契约测试** `tests/test_miniapp_smart_search.py`：定位小程序文件路径（环境变量 MINIAPP_ROOT 可覆盖），用 node 执行 search.js 的纯函数验证分词/同义词/加权/回退（有 node 则跑，无则退化为源码静态断言），并校验首页已接入 smartSearch 与热门词。

## 关键设计
1. **纯本地、零网络**：检索只用内存中的作品数组，不调用 wx.request，无合法域名依赖，离线可用。
2. **跟随动态清单**：作品来自 store.getWorks()（云端 works.json 拉取合并结果），新作品/下架作品自动进入/退出检索范围。
3. **通用词降权**：「美甲」「最新款」在美甲场景无区分度，列停用词，避免"猫眼美甲"被通用词稀释。
4. **可测性**：search.js 为纯函数无 wx 依赖，node 可直接 require 执行；工作台测试优先用 node 真跑断言，保证行为而非仅文本存在。

## 影响范围
- 新增小程序 `utils/search.js`
- 修改小程序 `pages/index/index.js`、`index.wxml`、`index.wxss`
- 新增工作台 `tests/test_miniapp_smart_search.py`
- 修改工作台 `sdd/specs/domains/asset-management/spec.md`（注册 SRCH-BR-001..004）

## 风险
- 中文分词无词典时用滑窗近似，可能拆出不词；通过停用词表与标签/同义词词典缓解。
- 无真机验收；行为由 node 纯函数测试 + 首页静态契约守护，真机体验待用户确认。
