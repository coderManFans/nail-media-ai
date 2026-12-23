# 工具协议
ToolSpec(id,version,params_schema,resource_class,timeout_seconds,available)；execute(ctx: ToolContext, input: ImageArtifact, params: Mapping) -> ToolResult。Context 仅提供受控临时目录、cancel token、deadline、模型 adapter；Artifact={relative_path,sha256,width,height,mime}；Result={status,artifact?,metrics,warnings,error_code?}。不接受任意路径、网络、shell。inspect 只读返回同 artifact；其他工具写新文件。输入 EXIF transpose 后处理，坐标基于当前步骤图像；保留 ICC 或明确转换 sRGB，禁止静默色偏。最大输入 40MP/20MB，输出 4096边长/16MP；超限先拒绝或用户选择 resize。每个 recipe 最后且仅一次 display_export，首步 inspect；超分最多一次，禁止在导出后处理。工具注册表和 schema 同源，版本变化使缓存失效。
quality_inspect: 尺寸、模糊度、亮度、解码检查；crop: 矩形必须完整位于输入；resize: 等比且不放大；sharpen: unsharp mask，amount=0为无操作；denoise: OpenCV 受控强度；super_resolution: adapter，2/4倍，超出预算拒绝，缺权重 MODEL_UNAVAILABLE，不用 bicubic 冒充；display_export: WebP/PNG/JPEG，透明图转JPEG需明确背景否则拒绝。CPU timeout 30s，超分180s（配置可调），子进程终止后清理临时文件。错误码 INVALID_PARAMS, INPUT_MISSING, INPUT_CHANGED, RESOURCE_BUSY, MODEL_UNAVAILABLE, TIMEOUT, CANCELLED, QUALITY_FAILED, IO_ERROR。


## 扩展工具（CHG-20261223-004）
watermark_removal: 文字水印检测+修复。params={mode?: 'auto'|'region', x?, y?, width?, height?, padding?(0-64), radius?(1-15)}；auto 用本机 Vision OCR 只修匹配平台/账号关键词（小红书/抖音/快手/微博/视频号/淘宝/水印/公众号/@ 等）的文字，未匹配 SKIPPED；region 修复手动像素矩形，越界或面积 >60% 拒绝；OCR 不可用时 auto 返回 MODEL_UNAVAILABLE；输出 PNG 无损，保留 alpha/ICC。
background_blur: 背景虚化、主体清晰。params={strength(1-30), feather?(0-20)}；主体遮罩用本机 Vision 前景实例遮罩，系统不支持时 MODEL_UNAVAILABLE；无主体/主体过小/几乎占满整图 SKIPPED；只模糊背景，不改尺寸，输出 PNG 无损。
新增两工具各自最多一次；顺序与既有中间步骤一致（首步 inspect，末步 display_export）。

### `text_removal` 去除图片文字（CHG-20261223-005 / EDIT1-BR-012）

- 资源类别 `cpu`，超时 60s，`padding` 0-64（默认 8），`radius` 1-15（默认 4），`min_confidence` 0-1（默认 0.3）。
- `mode=auto`：本机 Vision OCR 识别到的**全部**文字框（置信度 >= min_confidence）做 Telea 修复，含教程字幕/文案；
  无文字 -> SKIPPED；OCR 不可用 -> MODEL_UNAVAILABLE（提示改手动区域）。
- `mode=region`：手动像素矩形 x/y/width/height，必填；越界或 >60% 画面 -> INVALID_PARAMS。
- 与 `watermark_removal` 独立：去水印只认关键词、避免误删字幕；去除文字按用户意图删除全部文字。
