<script setup lang="ts">
import { computed } from 'vue'

const props = withDefaults(
  defineProps<{
    name: string
    size?: number
    strokeWidth?: number
    filled?: boolean
  }>(),
  { size: 20, strokeWidth: 1.8, filled: false },
)

const ICONS: Record<string, string[]> = {
  dashboard: ['M3 3h7v7H3z', 'M14 3h7v4h-7z', 'M14 11h7v10h-7z', 'M3 14h7v7H3z'],
  scan: [
    'M4 8V5a1 1 0 0 1 1-1h3',
    'M16 4h3a1 1 0 0 1 1 1v3',
    'M20 16v3a1 1 0 0 1-1 1h-3',
    'M8 20H5a1 1 0 0 1-1-1v-3',
    'M8 9h8v6H8z',
  ],
  assignments: [
    'M9 4h6v3H9z',
    'M9 5H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-3',
    'M8 12h8',
    'M8 16h5',
  ],
  textbook: [
    'M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2z',
    'M4 5v16',
    'M8 7h7',
    'M8 11h7',
  ],
  students: [
    'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2',
    'M9 11a4 4 0 1 0 0-8a4 4 0 0 0 0 8z',
    'M22 21v-2a4 4 0 0 0-3-3.87',
    'M16 3.13a4 4 0 0 1 0 7.75',
  ],
  chart: ['M4 20V10', 'M10 20V4', 'M16 20v-7', 'M22 20H2'],
  users: [
    'M12 12a3.5 3.5 0 1 0 0-7a3.5 3.5 0 0 0 0 7z',
    'M5 20a7 7 0 0 1 14 0',
    'M19 8h2',
    'M20 7v2',
  ],
  settings: [
    'M4 6h10',
    'M18 6h2',
    'M4 12h4',
    'M12 12h8',
    'M4 18h12',
    'M20 18h0',
    'M14 4v4',
    'M8 10v4',
    'M16 16v4',
  ],
  logout: ['M10 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h5', 'M15 8l4 4-4 4', 'M19 12H9'],
  menu: ['M4 6h16', 'M4 12h16', 'M4 18h16'],
  close: ['M6 6l12 12', 'M18 6L6 18'],
  upload: ['M12 16V4', 'M7 9l5-5l5 5', 'M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3'],
  plus: ['M12 5v14', 'M5 12h14'],
  search: ['M11 18a7 7 0 1 0 0-14a7 7 0 0 0 0 14z', 'M20 20l-4-4'],
  star: ['M12 3l2.7 5.6l6.1.9l-4.4 4.3l1 6.1L12 17l-5.4 2.9l1-6.1L3.2 9.5l6.1-.9z'],
  trash: [
    'M4 7h16',
    'M9 7V4h6v3',
    'M6 7l1 13h10l1-13',
    'M10 11v5',
    'M14 11v5',
  ],
  edit: ['M4 20h4L19 9l-4-4L4 16z', 'M13.5 6.5l4 4'],
  refresh: ['M20 11a8 8 0 0 0-14.9-3', 'M4 4v4h4', 'M4 13a8 8 0 0 0 14.9 3', 'M20 20v-4h-4'],
  download: ['M12 4v12', 'M7 11l5 5l5-5', 'M4 20h16'],
  check: ['M4 12l5 5L20 6'],
  alert: ['M12 3l10 18H2z', 'M12 9v5', 'M12 17h.01'],
  back: ['M19 12H5', 'M11 6l-6 6l6 6'],
  arrowRight: ['M5 12h14', 'M13 6l6 6l-6 6'],
  lock: [
    'M6 11h12a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1z',
    'M8 11V8a4 4 0 0 1 8 0v3',
    'M12 15v2',
  ],
  eye: ['M2 12s3.5-7 10-7s10 7 10 7s-3.5 7-10 7S2 12 2 12z', 'M12 15a3 3 0 1 0 0-6a3 3 0 0 0 0 6z'],
  eyeOff: [
    'M3 3l18 18',
    'M10.5 5.2A10.6 10.6 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-3.2 4.3',
    'M6.2 6.3A18 18 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 4.9-1.3',
    'M9.9 9.9a3 3 0 0 0 4.2 4.2',
  ],
  camera: [
    'M4 8h3l1.5-2h7L17 8h3a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z',
    'M12 17a3.5 3.5 0 1 0 0-7a3.5 3.5 0 0 0 0 7z',
  ],
  sparkles: [
    'M12 3l1.8 4.7L18.5 9.5l-4.7 1.8L12 16l-1.8-4.7L5.5 9.5l4.7-1.8z',
    'M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9z',
  ],
  image: [
    'M4 4h16a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1z',
    'M8.5 10a1.5 1.5 0 1 0 0-3a1.5 1.5 0 0 0 0 3z',
    'M3 17l5-5l4 4l3-3l6 6',
  ],
  clock: ['M12 21a9 9 0 1 0 0-18a9 9 0 0 0 0 18z', 'M12 7v5l3 2'],
  copy: ['M9 9h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V10a1 1 0 0 1 1-1z', 'M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1'],
  braille: [
    'M7 5.5a1.5 1.5 0 1 0 0 3a1.5 1.5 0 0 0 0-3z',
    'M7 10.5a1.5 1.5 0 1 0 0 3a1.5 1.5 0 0 0 0-3z',
    'M7 15.5a1.5 1.5 0 1 0 0 3a1.5 1.5 0 0 0 0-3z',
    'M17 5.5a1.5 1.5 0 1 0 0 3a1.5 1.5 0 0 0 0-3z',
    'M17 10.5a1.5 1.5 0 1 0 0 3a1.5 1.5 0 0 0 0-3z',
  ],
  shield: ['M12 3l8 3v6c0 5-3.5 8-8 9c-4.5-1-8-4-8-9V6z', 'M9 12l2 2l4-4'],
  key: ['M14 10a4 4 0 1 0-3.5 4L12 15.5V18h2.5v2H17v-2.5h2.5V15L18 13.5A4 4 0 0 0 14 10z', 'M14 10h.01'],
  filter: ['M4 5h16l-6 8v6l-4 2v-8z'],
  info: ['M12 21a9 9 0 1 0 0-18a9 9 0 0 0 0 18z', 'M12 11v5', 'M12 8h.01'],
  bookOpen: ['M2 5h7a3 3 0 0 1 3 3v12a2.5 2.5 0 0 0-2.5-2.5H2z', 'M22 5h-7a3 3 0 0 0-3 3v12a2.5 2.5 0 0 1 2.5-2.5H22z'],
  arrowUpRight: ['M7 17L17 7', 'M8 7h9v9'],
  wand: ['M15 4l5 5', 'M4 20l11-11', 'M18 13l.7 1.8L20.5 15.5l-1.8.7L18 18l-.7-1.8L15.5 15.5l1.8-.7z', 'M6 4l.5 1.3L8 6l-1.5.5L6 8l-.5-1.5L4 6l1.5-.7z'],
  save: ['M5 3h11l3 3v15H5z', 'M8 3v6h7V3', 'M8 21v-7h8v7'],
}

const paths = computed(() => ICONS[props.name] ?? ICONS.info!)
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    :stroke="filled ? 'none' : 'currentColor'"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    class="app-icon"
  >
    <path v-for="(d, index) in paths" :key="index" :d="d" :fill="filled ? 'currentColor' : 'none'" />
  </svg>
</template>
