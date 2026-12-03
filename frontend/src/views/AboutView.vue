<template>
  <div class="about">
    <el-card>
      <template #header>
        <span>关于 DocMind AI</span>
      </template>
      <p>智能文档知识库与工作流助手（全栈 Demo）。</p>
      <p>当前为阶段一：前端提问 → 后端调用大模型 → SSE 流式回显。</p>
      <p class="hint">此页为占位页，后续的知识库管理、文档上传、日志查看等功能将在此扩展。</p>
    </el-card>
  </div>
</template>

<style scoped>
.about {
  padding: 24px;
  display: flex;
  justify-content: center;
}

.hint {
  color: #909399;
  font-size: 13px;
}
</style>
