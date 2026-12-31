<script setup lang="ts">
import { reactive, ref } from 'vue'
import { auth, changePassword, logout } from '../auth'
import { errorHint, errorMessage } from '../api'
import { navigate } from '../router'
import { toast } from '../ui'
import AppIcon from '../components/AppIcon.vue'

const form = reactive({ old_password: '', new_password: '', confirm: '' })
const showPassword = ref(false)
const busy = ref(false)
const error = ref('')
const hint = ref('')

async function submit() {
  error.value = ''
  hint.value = ''
  if (!form.old_password || !form.new_password) {
    error.value = '请填写当前密码和新密码'
    return
  }
  if (form.new_password.length < 8) {
    error.value = '新密码长度至少为 8 位'
    return
  }
  if (form.new_password !== form.confirm) {
    error.value = '两次输入的新密码不一致'
    return
  }
  busy.value = true
  try {
    await changePassword(form.old_password, form.new_password)
    toast('新密码已生效，欢迎使用 BRAP')
    navigate('/')
  } catch (err) {
    error.value = errorMessage(err)
    hint.value = errorHint(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="force-page">
    <div class="force-card">
      <div class="force-brand">
        <span class="brand-mark" aria-hidden="true">
          <span class="dot on d1"></span>
          <span class="dot d2"></span>
          <span class="dot on d3"></span>
          <span class="dot d4"></span>
          <span class="dot on d5"></span>
          <span class="dot on d6"></span>
        </span>
        <div class="force-brand-text">
          <strong>BRAP</strong>
          <small>盲文识别与转写</small>
        </div>
      </div>
      <p class="eyebrow">FIRST LOGIN</p>
      <h1>首次登录，请先设置新密码</h1>
      <p class="force-lead">
        你好，{{ auth.user?.display_name }}。当前使用的是初始密码，为了账号安全，修改密码后才能继续使用 BRAP 工作台。
      </p>

      <div v-if="error" class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="17" />
        <div>
          <strong>{{ error }}</strong>
          <p v-if="hint">{{ hint }}</p>
        </div>
      </div>

      <form class="form-stack" @submit.prevent="submit">
        <label class="field">
          <span>当前初始密码</span>
          <div class="input-wrap">
            <input
              v-model="form.old_password"
              :type="showPassword ? 'text' : 'password'"
              autocomplete="current-password"
              placeholder="请输入管理员提供的初始密码"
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
        <label class="field">
          <span>新密码</span>
          <div class="input-wrap">
            <input
              v-model="form.new_password"
              :type="showPassword ? 'text' : 'password'"
              autocomplete="new-password"
              placeholder="至少 8 位，建议包含字母与数字"
            />
          </div>
          <small>建议使用 12 位以上、包含大小写字母、数字和符号的组合，不要与其他网站共用。</small>
        </label>
        <label class="field">
          <span>确认新密码</span>
          <div class="input-wrap">
            <input
              v-model="form.confirm"
              :type="showPassword ? 'text' : 'password'"
              autocomplete="new-password"
              placeholder="再输入一次新密码"
            />
          </div>
        </label>
        <button class="btn btn-primary btn-lg" type="submit" :disabled="busy">
          <span v-if="busy" class="spinner spinner-sm"></span>
          <template v-else>
            保存新密码并进入工作台
            <AppIcon name="arrowRight" :size="18" />
          </template>
        </button>
      </form>
      <button class="btn btn-ghost btn-sm force-logout" type="button" :disabled="busy" @click="logout">
        <AppIcon name="back" :size="15" />
        返回登录页
      </button>
    </div>
  </div>
</template>

<style scoped>
.force-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100vh;
  padding: 28px 18px;
  background:
    radial-gradient(circle at 12% 10%, rgba(177, 122, 44, 0.12), transparent 34%),
    radial-gradient(circle at 88% 88%, rgba(27, 77, 61, 0.12), transparent 38%),
    radial-gradient(circle at 1px 1px, rgba(23, 38, 31, 0.06) 1px, transparent 0) 0 0 / 22px 22px,
    var(--paper);
}

.force-card {
  width: 100%;
  max-width: 500px;
  padding: 34px 34px 28px;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 28px;
  box-shadow: var(--shadow);
}

.force-brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 28px;
}

.force-brand .brand-mark {
  background: var(--green-deep);
}

.force-brand-text {
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.force-brand-text strong {
  font-family: var(--font-serif);
  font-size: 21px;
  letter-spacing: 0.1em;
}

.force-brand-text small {
  margin-top: 3px;
  color: var(--muted);
  font-size: 11px;
  letter-spacing: 0.12em;
}

.force-card h1 {
  font-family: var(--font-serif);
  font-size: clamp(24px, 4vw, 30px);
  line-height: 1.35;
  letter-spacing: 0.01em;
  margin-bottom: 10px;
}

.force-lead {
  color: var(--muted);
  font-size: 13px;
  line-height: 1.8;
  margin-bottom: 20px;
}

.force-card .form-alert {
  margin-bottom: 14px;
}

.force-logout {
  margin-top: 18px;
  display: inline-flex;
}

@media (max-width: 560px) {
  .force-card {
    padding: 26px 20px 22px;
    border-radius: 22px;
  }
}
</style>
