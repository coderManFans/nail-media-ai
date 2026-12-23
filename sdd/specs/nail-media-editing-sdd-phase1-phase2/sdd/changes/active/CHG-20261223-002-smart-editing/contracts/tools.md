# 智能工具增量
smart_crop: MediaPipe adapter 返回手部 bbox/关键点与置信度；包含全部可见手部/甲面候选区域，加 padding 后求目标比例，越界或无法包含全部区域返回 NEEDS_MANUAL_CROP，不猜测。多手/足甲/遮挡低置信度降级。background_remove: 本地 rembg adapter 输出 alpha mask，保持前景原像素；background_blur: 只在背景 mask 区域模糊，边缘羽化，检查前景变化率；mask 空/满或低可信拒绝。导出 JPEG 与透明背景冲突时要求用户调整。AI review 只返回风险、理由和建议，不改变审核状态。指甲精细分割、生成式修复、换色不在本期。
