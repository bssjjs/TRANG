<script setup lang="ts">
import { reactive, ref, watch } from 'vue'
import { changePassword } from '../auth'
import { errorHint, errorMessage } from '../api'
import { toast } from '../ui'
import Modal from './Modal.vue'
import AppIcon from './AppIcon.vue'

const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{ close: [] }>()

const form = reactive({ old_password: '', new_password: '', confirm: '' })
const showPassword = ref(false)
const busy = ref(false)
const error = ref('')
const hint = ref('')

watch(
  () => props.open,
  (open) => {
    if (open) {
      form.old_password = ''
      form.new_password = ''
      form.confirm = ''
      showPassword.value = false
      error.value = ''
      hint.value = ''
    }
  },
)

async function submit() {
  error.value = ''
  hint.value = ''
  if (!form.old_password || !form.new_password) {
    error.value = '请填写原密码和新密码'
    return
  }
  if (form.new_password !== form.confirm) {
    error.value = '两次输入的新密码不一致'
    return
  }
  busy.value = true
  try {
    await changePassword(form.old_password, form.new_password)
    toast('密码已修改，其他设备上的登录已失效')
    emit('close')
  } catch (err) {
    error.value = errorMessage(err)
    hint.value = errorHint(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Modal :open="open" title="修改登录密码" eyebrow="ACCOUNT SECURITY" width="480px" @close="emit('close')">
    <form class="form-stack" @submit.prevent="submit">
      <div v-if="error" class="form-alert form-alert-error" role="alert">
        <AppIcon name="alert" :size="17" />
        <div>
          <strong>{{ error }}</strong>
          <p v-if="hint">{{ hint }}</p>
        </div>
      </div>
      <label class="field">
        <span>原密码</span>
        <div class="input-wrap">
          <input
            v-model="form.old_password"
            :type="showPassword ? 'text' : 'password'"
            autocomplete="current-password"
            placeholder="请输入当前使用的密码"
          />
          <button class="input-action" type="button" :aria-label="showPassword ? '隐藏密码' : '显示密码'" @click="showPassword = !showPassword">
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
        <small>建议使用 12 位以上、包含大小写字母、数字和符号的组合。</small>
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
      <div class="modal-actions">
        <button class="btn btn-ghost" type="button" :disabled="busy" @click="emit('close')">取消</button>
        <button class="btn btn-primary" type="submit" :disabled="busy">
          <span v-if="busy" class="spinner spinner-sm"></span>
          确认修改
        </button>
      </div>
    </form>
  </Modal>
</template>
