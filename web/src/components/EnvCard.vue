<script setup>
// Temperature and humidity on the dashboard (ADR-0050): the last days, and what this person has to sign.
import { onMounted, ref } from 'vue'
import { Button } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { api } from '../api'
import { t } from '../i18n'
import EnvDays from './EnvDays.vue'

const router = useRouter()
const v = ref(null)
onMounted(async () => { v.value = await api('/api/quality/environment/card').catch(() => null) })
</script>

<template>
  <section v-if="v" data-help="dashboard-environment" class="env-card mb-5 rounded-5 border border-outline-gray-2 bg-surface-base p-4">
    <div class="mb-3 flex flex-wrap items-center gap-3">
      <h2 class="text-base font-semibold text-ink-gray-9"><RouterLink to="/quality/environment" class="hover:underline">{{ t('Temperature and humidity') }}</RouterLink></h2>
      <span v-if="v.can_sign" class="text-base" :class="v.waiting.length ? 'text-ink-gray-8' : 'text-ink-gray-5'">{{ v.waiting.length ? t('{n} daily reports for you to sign', { n: v.waiting.length }) : t('Nothing for you to sign.') }}</span>
      <Button v-if="v.waiting.length" class="ms-auto" variant="solid" size="sm" icon-left="lucide-pen-line" :label="t('Review and sign')" @click="router.push(`/quality/environment/${v.waiting[0].day}`)" />
    </div>
    <EnvDays :days="v.days" />
  </section>
</template>
