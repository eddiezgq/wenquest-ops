<script setup>
// The last days of temperature and humidity as a row of results (ADR-0050); each opens its report.
import { t } from '../i18n'
defineProps({ days: { type: Array, required: true } })
const LOOK = { pass: ['bg-surface-green-2 text-ink-green-7', 'lucide-check'], warning: ['bg-surface-amber-1 text-ink-amber-8', 'lucide-triangle-alert'], fail: ['bg-surface-red-1 text-ink-red-7', 'lucide-octagon-alert'], incomplete: ['bg-surface-gray-2 text-ink-gray-7', 'lucide-circle-dashed'], unknown: ['bg-surface-gray-2 text-ink-gray-7', 'lucide-circle-help'] }
</script>

<template>
  <ul class="flex flex-wrap gap-2">
    <li v-for="d in days" :key="d.day"><RouterLink :to="`/quality/environment/${d.day}`" class="flex min-w-24 flex-col rounded-3 px-3 py-2 hover:underline" :class="LOOK[d.result][0]" :aria-label="`${d.day}: ${d.word}`">
      <span class="flex items-center gap-1.5 text-sm font-medium"><span :class="LOOK[d.result][1]" class="size-4" />{{ d.day.slice(5) }}</span>
      <span class="text-xs">{{ d.word }}</span><span class="text-xs opacity-80">{{ d.signed_by ? t('signed') : t('to sign') }}</span></RouterLink></li>
  </ul>
</template>
