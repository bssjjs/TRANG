<script setup lang="ts">
const stages = [
  { name: '拍照 / 上传', note: '手机调用系统相机，电脑上传或拖拽' },
  { name: 'YOLO 盲符检测', note: '真实模型输出盲符框、点位类别与置信度' },
  { name: '转写与校对', note: '现行盲文转中文，可疑处高亮并由教师确认' },
  { name: '批改与统计', note: '作业记录、学生错点、教材库与导出' },
]
</script>

<template>
  <main class="landing">
    <header class="hero">
      <p class="eyebrow">ODPlatform · 盲文视觉扩展</p>
      <h1>盲文识别与转写系统</h1>
      <p class="lead">
        用 YOLO 看懂每一个盲符，把盲文作业变成可对照、可校对、可批改的中文记录。
      </p>
      <p class="status">当前处于阶段 0：项目骨架与构建环境就绪，业务功能将在后续阶段逐步上线。</p>
    </header>

    <section class="cards" aria-label="规划功能">
      <article v-for="item in stages" :key="item.name" class="card">
        <h2>{{ item.name }}</h2>
        <p>{{ item.note }}</p>
      </article>
    </section>

    <footer class="foot">
      <span>手机与电脑共用同一系统</span>
      <span>局域网本地运行</span>
      <span>本地模型与资源</span>
    </footer>
  </main>
</template>
