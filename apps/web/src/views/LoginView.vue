<script setup lang="ts">
import { reactive, ref } from 'vue'
import { auth, login } from '../auth'
import { errorHint, errorMessage } from '../api'
import { navigate, route } from '../router'
import AppIcon from '../components/AppIcon.vue'

const form = reactive({ username: '', password: '' })
const showPassword = ref(false)
const busy = ref(false)
const error = ref('')
const hint = ref('')

async function submit() {
  error.value = ''
  hint.value = ''
  if (!form.username.trim() || !form.password) {
    error.value = '请输入用户名和密码'
    return
  }
  busy.value = true
  try {
    const user = await login(form.username.trim(), form.password)
    if (!user.must_change_password) {
      const target = route.path === '/login' || route.path === '/change-password' || route.path === '' ? '/' : route.path
      navigate(target)
    }
  } catch (err) {
    error.value = errorMessage(err)
    hint.value = errorHint(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <section class="login-story">
      <div class="story-pattern" aria-hidden="true">
        <span v-for="n in 28" :key="n" class="story-dot" :class="{ 'on': [1, 3, 4, 6, 8, 9, 12, 14, 15, 17, 20, 22, 23, 25, 28].includes(n) }"></span>
      </div>
      <div class="story-top">
        <div class="brand story-brand">
          <span class="brand-mark" aria-hidden="true">
            <span class="dot on d1"></span>
            <span class="dot d2"></span>
            <span class="dot on d3"></span>
            <span class="dot d4"></span>
            <span class="dot on d5"></span>
            <span class="dot on d6"></span>
          </span>
          <span class="brand-text">
            <strong>BRAP</strong>
            <small>盲文识别与转写</small>
          </span>
        </div>
        <span class="story-tag">毕业设计 · 盲文识别系统</span>
      </div>

      <div class="story-main">
        <p class="story-eyebrow">BRAILLE RECOGNITION &amp; TRANSCRIPTION</p>
        <h1>让每一个盲文点，<br />都被<em>准确读懂</em>。</h1>
        <p class="story-lead">
          从一张盲文图片出发，完成图像质量检查、凸点检测、拼音转码与人工校对，
          并把每一次识别沉淀为可回看、可导出的识别记录。
        </p>
        <ul class="story-features">
          <li>
            <span class="feature-icon"><AppIcon name="scan" :size="19" /></span>
            <div>
              <strong>YOLO 凸点检测</strong>
              <p>定位盲文页面中的凸点与盲符网格，输出凸点数、盲符格数与质量提醒。</p>
            </div>
          </li>
          <li>
            <span class="feature-icon"><AppIcon name="bookOpen" :size="19" /></span>
            <div>
              <strong>拼音转码 · 常用字点选</strong>
              <p>按行输出音节拼音、数字与标点；同音常用字由人工从候选中点选确认。</p>
            </div>
          </li>
          <li>
            <span class="feature-icon"><AppIcon name="chart" :size="19" /></span>
            <div>
              <strong>质量提醒与结果导出</strong>
              <p>提示模糊、过暗、倾斜、缺边与疑似漏点，支持导出 TXT、Word 与标注图。</p>
            </div>
          </li>
        </ul>
      </div>

      <div class="story-foot">
        <span class="story-dots" aria-hidden="true">⠋⠓⠑⠇⠇⠕</span>
        <p>本地部署 · 数据仅保存在本机 · 支持手机与电脑浏览器</p>
      </div>
    </section>

    <section class="login-panel">
      <div class="login-card">
        <div class="login-mobile-brand">
          <span class="brand-mark" aria-hidden="true">
            <span class="dot on d1"></span>
            <span class="dot d2"></span>
            <span class="dot on d3"></span>
            <span class="dot d4"></span>
            <span class="dot on d5"></span>
            <span class="dot on d6"></span>
          </span>
          <span class="brand-text">
            <strong>BRAP</strong>
            <small>盲文识别与转写</small>
          </span>
        </div>
        <p class="eyebrow">BRAP CONSOLE</p>
        <h2>登录 BRAP</h2>
        <p class="login-sub">使用管理员或教师账号进入盲文识别工作台。</p>

        <div v-if="auth.loginNotice" class="form-alert form-alert-info" role="status">
          <AppIcon name="info" :size="17" />
          <div>{{ auth.loginNotice }}</div>
        </div>
        <div v-if="error" class="form-alert form-alert-error" role="alert">
          <AppIcon name="alert" :size="17" />
          <div>
            <strong>{{ error }}</strong>
            <p v-if="hint">{{ hint }}</p>
          </div>
        </div>

        <form class="form-stack login-form" @submit.prevent="submit">
          <label class="field">
            <span>用户名</span>
            <div class="input-wrap">
              <input
                v-model="form.username"
                type="text"
                name="username"
                autocomplete="username"
                autocapitalize="none"
                spellcheck="false"
                placeholder="请输入账号用户名"
              />
            </div>
          </label>
          <label class="field">
            <span>密码</span>
            <div class="input-wrap">
              <input
                v-model="form.password"
                :type="showPassword ? 'text' : 'password'"
                name="password"
                autocomplete="current-password"
                placeholder="请输入登录密码"
              />
              <button
                class="input-action"
                type="button"
                :aria-label="showPassword ? '隐藏密码' : '显示密码'"
                @click="showPassword = !showPassword"
              >
                <AppIcon :name="showPassword ? 'eyeOff' : 'eye'" :size="18" />
              </button>
            </div>
          </label>
          <button class="btn btn-primary btn-lg login-submit" type="submit" :disabled="busy">
            <span v-if="busy" class="spinner spinner-sm"></span>
            <template v-else>
              进入工作台
              <AppIcon name="arrowRight" :size="18" />
            </template>
          </button>
        </form>

        <div class="login-note">
          <AppIcon name="lock" :size="15" />
          <p>首次登录需要使用初始密码设置新密码；如忘记密码，请联系管理员重置。</p>
        </div>
      </div>
      <p class="login-copyright">BRAP · 基于YOLO的盲文凸点定位与常用字符识别系统</p>
    </section>
  </div>
</template>

<style scoped>
.login-page {
  display: grid;
  grid-template-columns: minmax(0, 1.08fr) minmax(0, 0.92fr);
  min-height: 100vh;
  background: var(--paper);
}

.login-story {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  padding: 34px 48px 32px;
  color: #f5efe2;
  background:
    radial-gradient(circle at 86% 12%, rgba(214, 173, 103, 0.22), transparent 34%),
    radial-gradient(circle at 4% 96%, rgba(134, 190, 162, 0.16), transparent 32%),
    linear-gradient(155deg, #174235 0%, #10352a 48%, #0b261f 100%);
  overflow: hidden;
}

.story-pattern {
  position: absolute;
  right: -40px;
  top: 90px;
  display: grid;
  grid-template-columns: repeat(4, 44px);
  gap: 26px 38px;
  opacity: 0.22;
  transform: rotate(8deg);
  pointer-events: none;
}

.story-dot {
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: rgba(245, 239, 226, 0.14);
  border: 1px solid rgba(245, 239, 226, 0.22);
}

.story-dot.on {
  background: radial-gradient(circle at 35% 30%, #fff5dc, #dfb675);
  box-shadow: 0 6px 12px -4px rgba(0, 0, 0, 0.3);
}

.story-top,
.story-main,
.story-foot {
  position: relative;
  z-index: 1;
}

.story-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.story-brand .brand-text strong {
  font-size: 24px;
}

.story-tag {
  padding: 6px 12px;
  border: 1px solid rgba(245, 239, 226, 0.18);
  border-radius: 999px;
  color: rgba(245, 239, 226, 0.65);
  font-size: 11px;
  letter-spacing: 0.08em;
  white-space: nowrap;
}

.story-main {
  max-width: 560px;
  padding: 34px 0;
}

.story-eyebrow {
  color: #e0bd80;
  font-size: 10.5px;
  font-weight: 600;
  letter-spacing: 0.2em;
  margin-bottom: 18px;
}

.story-main h1 {
  font-family: var(--font-serif);
  font-size: clamp(34px, 3.8vw, 52px);
  font-weight: 700;
  line-height: 1.35;
  letter-spacing: 0.02em;
  color: #fbf5e8;
}

.story-main h1 em {
  position: relative;
  font-style: normal;
  color: #f0d29b;
}

.story-main h1 em::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 4px;
  height: 7px;
  border-radius: 50%;
  background: rgba(240, 210, 155, 0.24);
  z-index: -1;
}

.story-lead {
  margin-top: 18px;
  color: rgba(245, 239, 226, 0.68);
  font-size: 14.5px;
  line-height: 1.95;
  max-width: 480px;
}

.story-features {
  display: flex;
  flex-direction: column;
  gap: 16px;
  margin-top: 30px;
}

.story-features li {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.feature-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  flex-shrink: 0;
  border-radius: 11px;
  background: rgba(255, 255, 255, 0.08);
  border: 1px solid rgba(255, 255, 255, 0.1);
  color: #efd29c;
}

.story-features strong {
  display: block;
  margin-bottom: 2px;
  font-size: 14px;
  font-weight: 600;
  color: #fbf5e8;
}

.story-features p {
  color: rgba(245, 239, 226, 0.56);
  font-size: 12.5px;
  line-height: 1.7;
}

.story-foot {
  display: flex;
  align-items: center;
  gap: 12px;
  color: rgba(245, 239, 226, 0.45);
  font-size: 11.5px;
  letter-spacing: 0.04em;
}

.story-dots {
  font-size: 18px;
  letter-spacing: 0.32em;
  color: #e2c188;
}

.login-panel {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 42px 32px 28px;
  background:
    radial-gradient(circle at 1px 1px, rgba(23, 38, 31, 0.065) 1px, transparent 0) 0 0 / 24px 24px,
    var(--paper);
}

.login-card {
  width: 100%;
  max-width: 420px;
  padding: 34px 32px 30px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 26px;
  box-shadow: var(--shadow);
}

.login-mobile-brand {
  display: none;
  align-items: center;
  gap: 12px;
  margin-bottom: 26px;
}

.login-mobile-brand .brand-text {
  color: var(--ink);
}

.login-mobile-brand .brand-text strong {
  font-family: var(--font-serif);
  font-size: 20px;
  letter-spacing: 0.1em;
}

.login-mobile-brand .brand-text small {
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0.1em;
}

.login-mobile-brand .brand-mark {
  background: var(--green-deep);
}

.login-card h2 {
  font-family: var(--font-serif);
  font-size: 29px;
  font-weight: 700;
  letter-spacing: 0.02em;
  line-height: 1.3;
}

.login-sub {
  margin-top: 7px;
  margin-bottom: 22px;
  color: var(--muted);
  font-size: 13px;
}

.login-card .form-alert {
  margin-bottom: 14px;
}

.login-form {
  gap: 15px;
}

.login-form .field > span {
  color: var(--ink-2);
}

.login-submit {
  width: 100%;
  margin-top: 6px;
}

.login-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  margin-top: 22px;
  padding-top: 17px;
  border-top: 1px solid var(--line);
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.7;
}

.login-note .app-icon {
  flex-shrink: 0;
  margin-top: 2px;
  color: var(--gold-deep);
}

.login-copyright {
  margin-top: 24px;
  color: var(--faint);
  font-size: 11px;
  letter-spacing: 0.04em;
  text-align: center;
}

@media (max-width: 960px) {
  .login-page {
    grid-template-columns: minmax(0, 1fr);
  }

  .login-story {
    display: none;
  }

  .login-panel {
    padding: 28px 18px;
    justify-content: center;
  }

  .login-card {
    padding: 26px 22px 24px;
    border-radius: 22px;
  }

  .login-mobile-brand {
    display: flex;
  }

  .login-card h2 {
    font-size: 25px;
  }
}
</style>
