<script setup lang="ts">
import { computed, ref } from 'vue'
import { formatDateTime } from '../util'
import AppIcon from './AppIcon.vue'

export interface PickerItem {
  id: number
  title: string
  student_id?: number | null
  student_name?: string
  created_at?: string
  review_status?: string
}

const props = withDefaults(
  defineProps<{
    modelValue: number[]
    catalog: PickerItem[]
    known?: Record<number, PickerItem>
    loading?: boolean
    disabled?: boolean
  }>(),
  { known: () => ({}), loading: false, disabled: false },
)

const emit = defineEmits<{
  (event: 'update:modelValue', value: number[]): void
}>()

const keyword = ref('')

const itemMap = computed<Record<number, PickerItem>>(() => {
  const map: Record<number, PickerItem> = {}
  for (const item of props.catalog) map[item.id] = item
  for (const [key, item] of Object.entries(props.known || {})) map[Number(key)] = item
  return map
})

const selectedItems = computed<PickerItem[]>(() =>
  props.modelValue.map((id) => itemMap.value[id] || { id, title: `识别记录 #${id}`, student_name: '未关联学生' }),
)

const availableItems = computed<PickerItem[]>(() => {
  const query = keyword.value.trim().toLowerCase()
  return props.catalog.filter((item) => {
    if (props.modelValue.includes(item.id)) return false
    if (!query) return true
    return `${item.title} ${item.student_name || ''} ${item.id}`.toLowerCase().includes(query)
  })
})

function update(ids: number[]) {
  emit('update:modelValue', ids)
}

function add(id: number) {
  if (props.disabled || props.modelValue.includes(id)) return
  update([...props.modelValue, id])
}

function remove(index: number) {
  if (props.disabled) return
  const next = [...props.modelValue]
  next.splice(index, 1)
  update(next)
}

function move(index: number, delta: number) {
  if (props.disabled) return
  const target = index + delta
  if (target < 0 || target >= props.modelValue.length) return
  const next = [...props.modelValue]
  const [item] = next.splice(index, 1)
  if (item === undefined) return
  next.splice(target, 0, item)
  update(next)
}
</script>

<template>
  <div class="page-picker">
    <div class="picker-block">
      <div class="picker-head">
        <strong><AppIcon name="assignments" :size="15" /> 已选页面</strong>
        <span>{{ modelValue.length }} 页 · 按下方顺序展示与导出</span>
      </div>
      <div v-if="selectedItems.length === 0" class="picker-empty">
        还没有选择识别页。请从下方“可添加的识别记录”中添加，至少需要 1 页。
      </div>
      <ol v-else class="selected-list">
        <li v-for="(item, index) in selectedItems" :key="item.id">
          <span class="order-no">{{ index + 1 }}</span>
          <div class="sel-main">
            <strong>{{ item.title }}</strong>
            <small>
              #{{ item.id }} · {{ item.student_name || '未关联学生' }}
              <template v-if="item.review_status"> · {{ item.review_status === 'reviewed' ? '已人工校对' : '待人工校对' }}</template>
            </small>
          </div>
          <div class="sel-actions">
            <button
              type="button"
              class="order-btn"
              :disabled="disabled || index === 0"
              :aria-label="`第 ${index + 1} 页上移`"
              @click="move(index, -1)"
            >
              ↑
            </button>
            <button
              type="button"
              class="order-btn"
              :disabled="disabled || index === modelValue.length - 1"
              :aria-label="`第 ${index + 1} 页下移`"
              @click="move(index, 1)"
            >
              ↓
            </button>
            <button
              type="button"
              class="remove-btn"
              :disabled="disabled"
              :aria-label="`移除第 ${index + 1} 页`"
              @click="remove(index)"
            >
              <AppIcon name="trash" :size="15" />
            </button>
          </div>
        </li>
      </ol>
    </div>

    <div class="picker-block">
      <div class="picker-head">
        <strong><AppIcon name="scan" :size="15" /> 可添加的识别记录</strong>
        <span>共 {{ catalog.length }} 份已完成识别</span>
      </div>
      <div class="search-box picker-search">
        <AppIcon name="search" :size="15" />
        <input v-model="keyword" type="search" placeholder="搜索标题、学生或编号…" aria-label="搜索可添加的识别记录" />
      </div>
      <div v-if="loading" class="picker-loading">
        <span class="spinner spinner-sm"></span>
        正在加载识别记录…
      </div>
      <div v-else-if="catalog.length === 0" class="picker-empty">
        还没有已完成的识别记录。请先到“盲文识别”上传并完成一份作业。
      </div>
      <div v-else-if="availableItems.length === 0" class="picker-empty">
        {{ keyword.trim() ? '没有匹配的识别记录，换个关键词试试。' : '所有可用的识别记录都已添加到作业中。' }}
      </div>
      <div v-else class="available-list">
        <button
          v-for="item in availableItems"
          :key="item.id"
          type="button"
          class="avail-item"
          :disabled="disabled"
          @click="add(item.id)"
        >
          <div class="avail-main">
            <strong>{{ item.title }}</strong>
            <small>
              #{{ item.id }} · {{ item.student_name || '未关联学生' }}
              <template v-if="item.created_at"> · {{ formatDateTime(item.created_at) }}</template>
            </small>
          </div>
          <span class="avail-add">
            <AppIcon name="plus" :size="14" />
            添加
          </span>
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.page-picker {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.picker-block {
  border-radius: 13px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  padding: 12px;
}

.picker-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 4px 10px;
  margin-bottom: 9px;
}

.picker-head strong {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: var(--ink);
  font-size: 12.5px;
  font-weight: 600;
}

.picker-head strong .app-icon {
  color: var(--gold-deep);
}

.picker-head > span {
  color: var(--muted);
  font-size: 11px;
}

.picker-empty {
  padding: 16px 10px;
  border-radius: 10px;
  border: 1px dashed var(--line-strong);
  background: rgba(255, 253, 248, 0.65);
  color: var(--muted);
  font-size: 12px;
  line-height: 1.7;
  text-align: center;
}

.selected-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 216px;
  overflow-y: auto;
  scrollbar-width: thin;
}

.selected-list li {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: #fffdf8;
}

.order-no {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 7px;
  background: var(--green-deep);
  color: #fffaf0;
  font-size: 10.5px;
  font-weight: 600;
  flex-shrink: 0;
}

.sel-main {
  flex: 1;
  min-width: 0;
}

.sel-main strong {
  display: block;
  color: var(--ink);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sel-main small {
  display: block;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.sel-actions {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  flex-shrink: 0;
}

.order-btn,
.remove-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 27px;
  height: 27px;
  border-radius: 7px;
  border: 1px solid var(--line);
  background: var(--surface-soft);
  color: var(--ink-soft);
  font-size: 12px;
  cursor: pointer;
  line-height: 1;
}

.order-btn:hover:not(:disabled) {
  border-color: var(--green);
  color: var(--green-deep);
}

.remove-btn {
  color: #a0503f;
}

.remove-btn:hover:not(:disabled) {
  background: var(--red-soft);
  border-color: rgba(176, 68, 54, 0.25);
  color: #9c3b2e;
}

.order-btn:disabled,
.remove-btn:disabled {
  opacity: 0.35;
  cursor: not-allowed;
}

.picker-search {
  margin-bottom: 8px;
  background: #fffdf8;
}

.picker-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 18px 10px;
  color: var(--muted);
  font-size: 12px;
}

.available-list {
  display: flex;
  flex-direction: column;
  gap: 5px;
  max-height: 190px;
  overflow-y: auto;
  scrollbar-width: thin;
  padding-right: 2px;
}

.avail-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  width: 100%;
  text-align: left;
  padding: 7px 9px;
  border-radius: 10px;
  border: 1px solid var(--line);
  background: #fffdf8;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease;
}

.avail-item:hover:not(:disabled) {
  border-color: rgba(27, 77, 61, 0.35);
  background: #fff;
}

.avail-main {
  min-width: 0;
  flex: 1;
}

.avail-main strong {
  display: block;
  color: var(--ink);
  font-size: 12px;
  font-weight: 600;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.avail-main small {
  display: block;
  color: var(--muted);
  font-size: 10.5px;
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.avail-add {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 4px 8px;
  border-radius: 7px;
  background: var(--green-soft);
  color: var(--green-deep);
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
}

.avail-item:hover:not(:disabled) .avail-add {
  background: var(--green);
  color: #fffaf0;
}
</style>
