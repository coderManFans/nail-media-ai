# language: zh-CN
功能: 工作台前端删除联动作品清单

  @SYNC-BR-001
  场景: 删除接口接受同步清单参数并默认关闭
    假如 调用 POST /api/cloud/delete
    当 请求体未带 sync_manifest
    那么 只删除云端对象、不改动权威源与 works.json（向后兼容）
    并且 sync_manifest=true 时删除成功后触发清单联动

  @SYNC-BR-002
  场景: 联动受授权闸门与 dry-run 约束
    假如 真实删除未带显式授权，或请求为 dry-run
    当 触发清单联动
    那么 真实未授权时整个删除被拒绝（403）
    并且 dry-run 只返回 would_remove_works/remaining_works 预览，不写源清单文件、不写云端

  @SYNC-BR-003
  场景: 只按成功删除的 key 剔除作品
    假如 删除结果中含 failed 与 rejected 的 key
    当 同步清单
    那么 仅 deleted 的 key 对应 sha 从权威源剔除，failed/rejected 的作品保留
    并且 源清单写回后 works.json 重新发布，剔除数与实际删除数一致

  @SYNC-BR-004
  场景: 前端提供同步勾选与联动结果展示
    假如 用户在工作台删除区勾选「同步更新作品清单」（默认勾选）
    当 执行预览删除或确认删除
    那么 请求体带 sync_manifest=true，结果区展示剔除作品数/剩余数/发布状态
    并且 页面不再出现「静态清单」「仍需改清单」的过时文案（「无需重新提审」为正确说明，允许出现）
