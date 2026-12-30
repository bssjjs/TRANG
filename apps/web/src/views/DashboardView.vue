<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { api, errorMessage } from '../api'
import { auth } from '../auth'
import { navigate } from '../router'
import { toast } from '../ui'
import { formatDateTime, formatPercent, formatScore, formatThreshold, initialOf } from '../util'
import {
  gradingStatusLabel,
  gradingStatusTone,
  recognitionStatusLabel,
  recognitionStatusTone,
  reviewStatusTone,
} from '../labels'
import type {
  AssignmentSummary,
  ModelInfo,
  Page,
  RecognitionListPayload,
  RecognitionSummary,
  Statistics,
  Student,
  Textbook,
} from '../types'
import AppIcon from '../components/AppIcon.vue'
import AuthImage from '../components/AuthImage.vue'

const loading = ref(true)
const loadError = ref('')
const studentTotal = ref(0)
const stats = ref<Statistics | null>(null)
const recognitions = ref<RecognitionSummary[]>([])
const recognitionTotal = ref(0)
const assignments = ref<AssignmentSummary[]>([])
const assignmentTotal = ref(0)
const textbooks = ref<Textbook[]>([])
const textbookTotal = ref(0)
const model = ref<ModelInfo | null>(null)
const studentsFailed = ref(false)
const statsFailed = ref(false)
const recognitionsFailed = ref(false)
const assignmentsFailed = ref(false)
const textbooksFailed = ref(false)
const modelFailed = ref(false)
const allFailed = ref(false)

const greeting = computed(() => {
  const hour = new Date().getHours()
  if (hour < 6) return '夜深了'
  if (hour < 12) return '早上好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
})

const todayLabel = computed(() => {
  const now = new Date()
  const weekdays = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六']
  return `${now.getFullYear()} 年 ${now.getMonth() + 1} 月 ${now.getDate()} 日 · ${weekdays[now.getDay()]}`
})

const favoriteTextbooks = computed(() => textbooks.value.filter((item) => item.favorite).slice(0, 2))

const metrics = computed(() => [
  {
    label: '在册学生',
    value: studentsFailed.value ? '—' : String(studentTotal.value),
    unit: studentsFailed.value ? '' : '人',
    note: studentsFailed.value ? '数据暂时无法加载' : '用于关联识别与批改记录',
    icon: 'students',
    tone: 'green',
  },
  {
    label: '识别记录',
    value: recognitionsFailed.value ? '—' : String(recognitionTotal.value),
    unit: recognitionsFailed.value ? '' : '份',
    note: recognitionsFailed.value ? '数据暂时无法加载' : '原始图片与检测结果留存',
    icon: 'scan',
    tone: 'gold',
  },
  {
    label: '批改记录',
    value: assignmentsFailed.value ? '—' : String(assignmentTotal.value),
    unit: assignmentsFailed.value ? '' : '份',
    note: assignmentsFailed.value
      ? '数据暂时无法加载'
      : statsFailed.value
        ? '批改概况暂时无法加载'
        : stats.value
          ? `其中 ${stats.value.summary.graded_count} 份已批改`
          : '按学生归档作业',
    icon: 'assignments',
    tone: 'blue',
  },
  {
    label: '平均得分',
    value: statsFailed.value
      ? '—'
      : stats.value?.summary.average_score === null || stats.value?.summary.average_score === undefined
        ? '—'
        : formatScore(stats.value.summary.average_score),
    unit: statsFailed.value
      ? ''
      : stats.value?.summary.average_score === null || stats.value?.summary.average_score === undefined
        ? ''
        : '分',
    note: statsFailed.value ? '数据暂时无法加载' : '基于已录入分数的批改记录',
    icon: 'chart',
    tone: 'green',
  },
])

async function loadDashboard() {
  loading.value = true
  loadError.value = ''
  studentsFailed.value = false
  statsFailed.value = false
  recognitionsFailed.value = false
  assignmentsFailed.value = false
  textbooksFailed.value = false
  modelFailed.value = false
  allFailed.value = false
  const results = await Promise.allSettled([
    api.get<Page<Student>>('/students?limit=1&offset=0'),
    api.get<Statistics>('/statistics'),
    api.get<RecognitionListPayload>('/recognitions?limit=5&offset=0'),
    api.get<Page<AssignmentSummary>>('/assignments?limit=5&offset=0'),
    api.get<{ items: Textbook[]; total: number }>('/textbooks'),
    api.get<ModelInfo>('/system/model'),
  ])
  const [studentsRes, statsRes, recogRes, assignRes, bookRes, modelRes] = results
  let failures = 0
  const failedLabels: string[] = []
  if (studentsRes.status === 'fulfilled') studentTotal.value = studentsRes.value.total
  else {
    failures += 1
    studentsFailed.value = true
    failedLabels.push('在册学生')
  }
  if (statsRes.status === 'fulfilled') stats.value = statsRes.value
  else {
    failures += 1
    statsFailed.value = true
    failedLabels.push('统计数据')
  }
  if (recogRes.status === 'fulfilled') {
    recognitions.value = recogRes.value.items
    recognitionTotal.value = recogRes.value.total
  } else {
    failures += 1
    recognitionsFailed.value = true
    failedLabels.push('最近识别')
  }
  if (assignRes.status === 'fulfilled') {
    assignments.value = assignRes.value.items
    assignmentTotal.value = assignRes.value.total
  } else {
    failures += 1
    assignmentsFailed.value = true
    failedLabels.push('最近批改')
  }
  if (bookRes.status === 'fulfilled') {
    textbooks.value = bookRes.value.items
    textbookTotal.value = bookRes.value.total
  } else {
    failures += 1
    textbooksFailed.value = true
    failedLabels.push('教材书架')
  }
  if (modelRes.status === 'fulfilled') model.value = modelRes.value
  else {
    failures += 1
    modelFailed.value = true
    failedLabels.push('模型信息')
  }
  if (failures > 0) {
    allFailed.value = failures === results.length
    loadError.value = allFailed.value
      ? errorMessage(results[0]!.status === 'rejected' ? results[0]!.reason : null)
      : `部分工作台数据未能加载（${failedLabels.join('、')}），相关区域暂不可用。`
    toast(loadError.value, 'error')
  }
  loading.value = false
}

onMounted(loadDashboard)
</script>

<template>
  <div class="page dashboard">
    <section class="dash-hero">
      <div class="hero-pattern" aria-hidden="true">
        <span v-for="n in 24" :key="n" class="hero-dot" :class="{ on: [2, 3, 5, 7, 8, 10, 11, 13, 15, 18, 19, 21, 22, 24].includes(n) }"></span>
      </div>
      <div class="hero-copy">
        <p class="hero-eyebrow">
          <span class="hero-pulse"></span>
          WORKBENCH · {{ todayLabel }}
        </p>
        <h1>
          {{ greeting }}，{{ auth.user?.display_name }}。
          <br />
          <span>今天也从一张盲文作业开始。</span>
        </h1>
        <p class="hero-lead">
          上传图片，系统会依次完成质量检查、盲符检测和规则转写；可疑处已为你标出，核对后再形成批改记录。
        </p>
        <div class="hero-actions">
          <button class="btn btn-gold btn-lg" type="button" @click="navigate('/recognize')">
            <AppIcon name="camera" :size="18" />
            开始盲文识别
          </button>
          <button class="btn btn-hero-ghost btn-lg" type="button" @click="navigate('/assignments')">
            <AppIcon name="assignments" :size="18" />
            查看批改记录
          </button>
        </div>
      </div>
      <div class="hero-aside">
        <div class="hero-model-card">
          <span class="hero-model-caption">当前检测模型</span>
          <strong>{{ modelFailed ? '模型信息暂不可用' : model?.model ?? 'DSBI · YOLO 检测' }}</strong>
          <div v-if="modelFailed" class="hero-model-row">
            <span>状态</span>
            <b>加载失败，阈值与指标暂不可用</b>
          </div>
          <div v-else class="hero-model-row">
            <span>置信度阈值</span>
            <b>{{ model ? formatThreshold(model.threshold.effective) : '—' }}</b>
          </div>
          <div v-if="!modelFailed" class="hero-model-row">
            <span>验证集 mAP50</span>
            <b>{{ model ? formatPercent(model.val?.metrics?.mAP50) : '—' }}</b>
          </div>
          <button class="hero-model-link" type="button" @click="navigate('/settings')">
            查看模型说明
            <AppIcon name="arrowUpRight" :size="14" />
          </button>
        </div>
      </div>
    </section>

    <div v-if="loadError" class="form-alert form-alert-error dash-error" role="alert">
      <AppIcon name="alert" :size="18" />
      <div>
        <strong>{{ loadError }}</strong>
        <p>{{ allFailed ? '请确认后端服务已启动，然后重试。' : '失败的区域已标记为暂不可用，可点击“重新加载”重试。' }}</p>
      </div>
      <button class="btn btn-sm btn-ghost" type="button" @click="loadDashboard">重新加载</button>
    </div>

    <section class="metric-grid" aria-label="关键数据">
      <article v-for="item in metrics" :key="item.label" class="metric-card">
        <div class="metric-top">
          <span class="metric-icon" :class="`tone-${item.tone}`"><AppIcon :name="item.icon" :size="19" /></span>
          <span class="metric-label">{{ item.label }}</span>
        </div>
        <div v-if="loading" class="skeleton metric-skeleton"></div>
        <div v-else class="metric-value">
          <strong>{{ item.value }}</strong>
          <span>{{ item.unit }}</span>
        </div>
        <p class="metric-note">{{ item.note }}</p>
      </article>
    </section>

    <div class="dash-columns">
      <section class="card card-pad recent-card">
        <div class="section-head">
          <div>
            <h2 class="section-title">最近识别</h2>
            <p class="section-sub">最新的原始图、检测图与转写结果</p>
          </div>
          <button class="link-btn" type="button" @click="navigate('/recognize')">
            全部记录 <AppIcon name="arrowRight" :size="15" />
          </button>
        </div>
        <div v-if="loading" class="loading-block"><span class="spinner"></span>正在读取工作台…</div>
        <div v-else-if="recognitionsFailed" class="empty-wrap" role="alert">
          <div class="empty-icon"><AppIcon name="alert" :size="26" /></div>
          <h3>最近识别暂时无法加载</h3>
          <p>识别记录请求失败，这里不代表没有记录。请稍后重试。</p>
          <button class="btn btn-primary btn-sm" type="button" @click="loadDashboard">重新加载</button>
        </div>
        <div v-else-if="recognitions.length === 0" class="empty-wrap">
          <div class="empty-icon"><AppIcon name="scan" :size="26" /></div>
          <h3>还没有识别记录</h3>
          <p>上传第一张盲文作业照片，体验从检测到转写的完整流程。</p>
          <button class="btn btn-primary btn-sm" type="button" @click="navigate('/recognize')">去识别第一张</button>
        </div>
        <ul v-else class="recent-list">
          <li v-for="item in recognitions" :key="item.id">
            <button class="recent-item" type="button" @click="navigate(`/recognitions/${item.id}`)">
              <div class="recent-thumb">
                <AuthImage :src="item.images.original" :alt="item.title" />
              </div>
              <div class="recent-info">
                <strong>{{ item.title }}</strong>
                <span>
                  {{ item.student?.name ? `${item.student.name} · ${item.student.class_name || '未填班级'}` : '未关联学生' }}
                  · {{ formatDateTime(item.created_at) }}
                </span>
              </div>
              <div class="recent-badges">
                <span class="badge badge-dot" :class="`badge-${recognitionStatusTone(item.status)}`">{{ recognitionStatusLabel(item.status) }}</span>
                <span v-if="item.status === 'completed'" class="badge" :class="`badge-${reviewStatusTone(item.review_status)}`">
                  {{ item.review_status === 'reviewed' ? '已校对' : `疑点 ${item.summary.suspicious_lines}` }}
                </span>
              </div>
              <AppIcon name="arrowRight" :size="17" class="recent-arrow" />
            </button>
          </li>
        </ul>
      </section>

      <section class="card card-pad recent-card">
        <div class="section-head">
          <div>
            <h2 class="section-title">最近批改</h2>
            <p class="section-sub">按学生归档的作业与批改进度</p>
          </div>
          <button class="link-btn" type="button" @click="navigate('/assignments')">
            全部作业 <AppIcon name="arrowRight" :size="15" />
          </button>
        </div>
        <div v-if="loading" class="loading-block"><span class="spinner"></span>正在读取工作台…</div>
        <div v-else-if="assignmentsFailed" class="empty-wrap" role="alert">
          <div class="empty-icon"><AppIcon name="alert" :size="26" /></div>
          <h3>最近批改暂时无法加载</h3>
          <p>批改记录请求失败，这里不代表没有记录。请稍后重试。</p>
          <button class="btn btn-primary btn-sm" type="button" @click="loadDashboard">重新加载</button>
        </div>
        <div v-else-if="assignments.length === 0" class="empty-wrap">
          <div class="empty-icon"><AppIcon name="assignments" :size="26" /></div>
          <h3>还没有批改记录</h3>
          <p>把识别结果归入学生作业后，就可以逐项记录错点、评分与导出。</p>
          <button class="btn btn-primary btn-sm" type="button" @click="navigate('/assignments')">新建批改记录</button>
        </div>
        <ul v-else class="assignment-list">
          <li v-for="item in assignments" :key="item.id">
            <button class="assignment-row" type="button" @click="navigate(`/assignments/${item.id}`)">
              <span class="avatar avatar-soft">{{ initialOf(item.student.name) }}</span>
              <div class="assignment-info">
                <strong>{{ item.title }}</strong>
                <span>{{ item.student.name }} · {{ item.student.class_name || '未填班级' }} · {{ item.page_count }} 页</span>
              </div>
              <div class="assignment-side">
                <span class="badge" :class="`badge-${gradingStatusTone(item.grading.grading_status)}`">{{ gradingStatusLabel(item.grading.grading_status) }}</span>
                <span class="assignment-score">{{ item.grading.score !== null ? `${formatScore(item.grading.score)} 分` : '—' }}</span>
              </div>
            </button>
          </li>
        </ul>
      </section>
    </div>

    <div class="dash-bottom">
      <section class="card card-pad workflow-card">
        <div class="section-head">
          <div>
            <h2 class="section-title">一次完整的识别与批改</h2>
            <p class="section-sub">从原图到教学记录，三步完成</p>
          </div>
          <span class="badge badge-gold">教学流程</span>
        </div>
        <ol class="workflow-steps">
          <li>
            <span class="step-no">01</span>
            <div class="step-body">
              <strong>上传并识别</strong>
              <p>支持手机拍照与相册选图；系统先检查清晰度、亮度与完整度，再执行检测与转写。</p>
            </div>
            <button class="link-btn" type="button" @click="navigate('/recognize')">去上传 <AppIcon name="arrowRight" :size="14" /></button>
          </li>
          <li>
            <span class="step-no">02</span>
            <div class="step-body">
              <strong>对照原图逐行校对</strong>
              <p>系统高亮可疑行与可疑词，可对照原图、检测标注图修改，保存后标记“已人工校对”。</p>
            </div>
            <button class="link-btn" type="button" @click="navigate('/recognize')">查看记录 <AppIcon name="arrowRight" :size="14" /></button>
          </li>
          <li>
            <span class="step-no">03</span>
            <div class="step-body">
              <strong>归入作业并批改</strong>
              <p>关联学生，记录漏检、误识与学生书写错误，填写等级与评语，导出 TXT、Word 与标注图。</p>
            </div>
            <button class="link-btn" type="button" @click="navigate('/assignments')">去批改 <AppIcon name="arrowRight" :size="14" /></button>
          </li>
        </ol>
      </section>

      <section class="card card-pad shelf-card">
        <div class="section-head">
          <div>
            <h2 class="section-title">教材书架</h2>
            <p class="section-sub">教学中常用的课文与参考文本</p>
          </div>
          <button class="link-btn" type="button" @click="navigate('/textbooks')">
            {{ textbooksFailed ? '查看教材' : `全部 ${textbookTotal} 本` }} <AppIcon name="arrowRight" :size="15" />
          </button>
        </div>
        <div v-if="loading" class="loading-block"><span class="spinner"></span>正在读取教材…</div>
        <template v-else>
          <div v-if="textbooksFailed" class="shelf-empty" role="alert">
            <p>教材数据暂时无法加载，这里不代表没有教材。请稍后重试。</p>
            <button class="btn btn-soft btn-sm" type="button" @click="loadDashboard">重新加载</button>
          </div>
          <template v-else>
            <div v-if="favoriteTextbooks.length > 0" class="shelf-favorites">
              <button
                v-for="book in favoriteTextbooks"
                :key="book.id"
                class="book-mini"
                type="button"
                @click="navigate('/textbooks', { id: book.id })"
              >
                <span class="book-spine"></span>
                <span class="book-mini-body">
                  <strong>{{ book.title }}</strong>
                  <small>{{ book.description || '常用盲文教材' }}</small>
                </span>
                <AppIcon name="star" :size="14" filled />
              </button>
            </div>
            <div v-else class="shelf-empty">
              <p>还没有收藏教材。收藏的教材会优先显示在这里，并参与识别时的词库参考。</p>
              <button class="btn btn-soft btn-sm" type="button" @click="navigate('/textbooks')">
                <AppIcon name="bookOpen" :size="15" />
                浏览教材库
              </button>
            </div>
            <div class="shelf-meta">
              <span><AppIcon name="textbook" :size="15" /> 内置课文与盲文对照表可用</span>
              <span v-if="stats && !statsFailed"><AppIcon name="check" :size="15" /> 累计已完成 {{ stats.summary.reviewed_page_count }} 页人工校对</span>
            </div>
          </template>
        </template>
      </section>
    </div>
  </div>
</template>

<style scoped>
.dash-hero {
  position: relative;
  display: flex;
  align-items: stretch;
  justify-content: space-between;
  gap: 28px;
  padding: 34px 36px;
  margin-bottom: 20px;
  border-radius: var(--radius-xl);
  color: #f8f2e5;
  background:
    radial-gradient(circle at 90% 10%, rgba(218, 178, 108, 0.2), transparent 34%),
    radial-gradient(circle at 8% 100%, rgba(116, 172, 146, 0.2), transparent 36%),
    linear-gradient(140deg, #1a493b 0%, #11372c 55%, #0d2b23 100%);
  box-shadow: 0 30px 60px -38px rgba(10, 35, 26, 0.9);
  overflow: hidden;
}

.hero-pattern {
  position: absolute;
  right: 24%;
  top: 12px;
  display: grid;
  grid-template-columns: repeat(6, 10px);
  gap: 26px 34px;
  opacity: 0.28;
  transform: rotate(10deg);
  pointer-events: none;
}

.hero-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: rgba(248, 242, 229, 0.1);
  border: 1px solid rgba(248, 242, 229, 0.18);
}

.hero-dot.on {
  background: radial-gradient(circle at 35% 30%, #fff5dc, #e1b875);
  box-shadow: 0 4px 8px -2px rgba(0, 0, 0, 0.35);
}

.hero-copy {
  position: relative;
  z-index: 1;
  max-width: 640px;
}

.hero-eyebrow {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #e5c58d;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.13em;
  margin-bottom: 14px;
}

.hero-pulse {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: #e5c58d;
  box-shadow: 0 0 0 4px rgba(229, 197, 141, 0.18);
}

.hero-copy h1 {
  font-family: var(--font-serif);
  font-size: clamp(26px, 2.8vw, 37px);
  font-weight: 700;
  line-height: 1.42;
  letter-spacing: 0.01em;
  color: #fcf7ec;
}

.hero-copy h1 span {
  color: #edcd94;
}

.hero-lead {
  margin-top: 14px;
  max-width: 560px;
  color: rgba(248, 242, 229, 0.66);
  font-size: 13.5px;
  line-height: 1.85;
}

.hero-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  margin-top: 22px;
}

.btn-hero-ghost {
  color: #f8f2e5;
  background: rgba(255, 255, 255, 0.06);
  border-color: rgba(248, 242, 229, 0.22);
}

.btn-hero-ghost:hover {
  background: rgba(255, 255, 255, 0.12);
}

.hero-aside {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  flex-shrink: 0;
}

.hero-model-card {
  width: 228px;
  padding: 18px;
  border-radius: 18px;
  background: rgba(255, 255, 255, 0.07);
  border: 1px solid rgba(255, 255, 255, 0.13);
  backdrop-filter: blur(8px);
}

.hero-model-caption {
  display: block;
  color: rgba(248, 242, 229, 0.5);
  font-size: 10.5px;
  letter-spacing: 0.1em;
  margin-bottom: 5px;
}

.hero-model-card > strong {
  display: block;
  font-family: var(--font-serif);
  font-size: 16px;
  line-height: 1.5;
  color: #fcf7ec;
  margin-bottom: 13px;
  word-break: break-word;
}

.hero-model-row {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 0;
  border-top: 1px solid rgba(255, 255, 255, 0.09);
  color: rgba(248, 242, 229, 0.62);
  font-size: 11.5px;
}

.hero-model-row b {
  color: #f4deb6;
  font-weight: 600;
}

.hero-model-link {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  margin-top: 10px;
  padding: 0;
  border: none;
  background: transparent;
  color: #e6c891;
  font-size: 11.5px;
  font-weight: 600;
}

.hero-model-link:hover {
  color: #fff0d2;
}

.dash-error {
  margin-bottom: 18px;
  align-items: center;
}

.dash-error .btn {
  margin-left: auto;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 20px;
}

.metric-card {
  padding: 18px 19px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 20px;
  box-shadow: var(--shadow-sm);
}

.metric-top {
  display: flex;
  align-items: center;
  gap: 9px;
}

.metric-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 10px;
  flex-shrink: 0;
}

.tone-green {
  color: var(--green);
  background: var(--green-soft);
}

.tone-gold {
  color: var(--gold-deep);
  background: var(--gold-soft);
}

.tone-blue {
  color: var(--blue);
  background: var(--blue-soft);
}

.metric-label {
  color: var(--muted);
  font-size: 12.5px;
  font-weight: 500;
}

.metric-value {
  display: flex;
  align-items: baseline;
  gap: 4px;
  margin: 13px 0 4px;
}

.metric-value strong {
  font-family: var(--font-serif);
  font-size: 32px;
  font-weight: 700;
  line-height: 1.1;
  letter-spacing: -0.01em;
  color: var(--ink);
  font-variant-numeric: tabular-nums;
}

.metric-value span {
  color: var(--muted);
  font-size: 12px;
}

.metric-note {
  color: var(--faint);
  font-size: 11.5px;
  line-height: 1.55;
}

.metric-skeleton {
  width: 72px;
  height: 32px;
  margin: 13px 0 7px;
}

.dash-columns {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(0, 1fr);
  gap: 18px;
  margin-bottom: 18px;
}

.recent-card {
  min-height: 360px;
}

.recent-list {
  display: flex;
  flex-direction: column;
}

.recent-list li + li {
  border-top: 1px solid var(--line);
}

.recent-item {
  display: flex;
  align-items: center;
  gap: 13px;
  width: 100%;
  padding: 11px 8px;
  margin: 0 -8px;
  border: none;
  border-radius: 13px;
  background: transparent;
  text-align: left;
  transition: background 0.18s ease;
  width: calc(100% + 16px);
}

.recent-item:hover {
  background: var(--surface-soft);
}

.recent-thumb {
  width: 64px;
  height: 48px;
  flex-shrink: 0;
  border-radius: 10px;
  overflow: hidden;
  border: 1px solid var(--line);
}

.recent-thumb :deep(.auth-image) {
  min-height: 0;
}

.recent-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
  flex: 1;
}

.recent-info strong {
  font-size: 13.5px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-info span {
  color: var(--muted);
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.recent-badges {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 4px;
  flex-shrink: 0;
}

.recent-arrow {
  color: var(--faint);
  flex-shrink: 0;
}

.empty-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 30px 16px 12px;
  text-align: center;
}

.empty-wrap h3 {
  font-family: var(--font-serif);
  font-size: 17px;
  margin: 10px 0 5px;
}

.empty-wrap p {
  max-width: 330px;
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.75;
  margin-bottom: 14px;
}

.assignment-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.assignment-row {
  display: flex;
  align-items: center;
  gap: 11px;
  width: calc(100% + 16px);
  margin: 0 -8px;
  padding: 10px 8px;
  border: none;
  border-radius: 13px;
  background: transparent;
  text-align: left;
  transition: background 0.18s ease;
}

.assignment-row:hover {
  background: var(--surface-soft);
}

.avatar-soft {
  background: var(--green-soft);
  color: var(--green-deep);
  box-shadow: none;
  width: 34px;
  height: 34px;
  border-radius: 11px;
  font-size: 13px;
}

.assignment-info {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  flex: 1;
}

.assignment-info strong {
  font-size: 13px;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.assignment-info span {
  color: var(--muted);
  font-size: 11.5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.assignment-side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 3px;
  flex-shrink: 0;
}

.assignment-score {
  color: var(--muted);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}

.dash-bottom {
  display: grid;
  grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);
  gap: 18px;
}

.workflow-steps {
  display: flex;
  flex-direction: column;
}

.workflow-steps li {
  display: flex;
  align-items: flex-start;
  gap: 13px;
  padding: 13px 0;
  border-top: 1px solid var(--line);
}

.workflow-steps li:first-child {
  border-top: none;
  padding-top: 4px;
}

.step-no {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  height: 34px;
  flex-shrink: 0;
  border-radius: 11px;
  background: var(--surface-warm);
  color: var(--gold-deep);
  font-family: var(--font-serif);
  font-size: 12.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
}

.step-body {
  flex: 1;
  min-width: 0;
}

.step-body strong {
  display: block;
  font-size: 13.5px;
  color: var(--ink);
  margin-bottom: 2px;
}

.step-body p {
  color: var(--muted);
  font-size: 12px;
  line-height: 1.75;
}

.workflow-steps .link-btn {
  flex-shrink: 0;
  margin-top: 3px;
}

.shelf-favorites {
  display: flex;
  flex-direction: column;
  gap: 9px;
}

.book-mini {
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  padding: 11px 13px;
  border-radius: 13px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  text-align: left;
  transition: border-color 0.18s ease, transform 0.18s ease;
  color: var(--gold);
}

.book-mini:hover {
  border-color: rgba(177, 122, 44, 0.35);
  transform: translateY(-1px);
}

.book-spine {
  width: 6px;
  height: 38px;
  border-radius: 4px;
  background: linear-gradient(180deg, #295b49, #1a4034);
  flex-shrink: 0;
}

.book-mini-body {
  display: flex;
  flex-direction: column;
  min-width: 0;
  flex: 1;
}

.book-mini-body strong {
  font-family: var(--font-serif);
  font-size: 13px;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.book-mini-body small {
  color: var(--muted);
  font-size: 11px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.shelf-empty {
  padding: 10px 0 4px;
}

.shelf-empty p {
  color: var(--muted);
  font-size: 12.5px;
  line-height: 1.8;
  margin-bottom: 12px;
}

.shelf-meta {
  display: flex;
  flex-direction: column;
  gap: 7px;
  margin-top: 14px;
  padding-top: 13px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 11.5px;
}

.shelf-meta span {
  display: flex;
  align-items: center;
  gap: 7px;
}

.shelf-meta .app-icon {
  color: var(--gold-deep);
}

@media (max-width: 1180px) {
  .metric-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .hero-aside {
    display: none;
  }

  .dash-bottom {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 900px) {
  .dash-columns {
    grid-template-columns: minmax(0, 1fr);
  }

  .recent-card {
    min-height: 0;
  }
}

@media (max-width: 720px) {
  .dash-hero {
    padding: 24px 20px;
    border-radius: 24px;
    margin-bottom: 16px;
  }

  .hero-eyebrow {
    font-size: 9.5px;
    letter-spacing: 0.08em;
  }

  .hero-copy h1 {
    font-size: 25px;
  }

  .hero-lead {
    font-size: 12.5px;
  }

  .hero-actions .btn {
    flex: 1 1 140px;
    padding: 0 14px;
    font-size: 13px;
  }

  .metric-grid {
    gap: 10px;
    margin-bottom: 16px;
  }

  .metric-card {
    padding: 14px;
    border-radius: 16px;
  }

  .metric-value strong {
    font-size: 27px;
  }

  .metric-note {
    display: none;
  }

  .recent-badges .badge:last-child {
    display: none;
  }

  .recent-arrow {
    display: none;
  }

  .workflow-steps li {
    flex-wrap: wrap;
  }

  .workflow-steps .link-btn {
    margin-left: 47px;
  }
}
</style>
