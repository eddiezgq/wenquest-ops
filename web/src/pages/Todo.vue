<script setup>
// The to-do centre (ADR-0040 40b): everything waiting on me across the modules in one list by due date, and my notices.
import { ref, onMounted } from 'vue'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'

const v = ref(null)
const error = ref('')
const SRC = { form: 'Approval task', ncr: 'Nonconformance', capa: 'CAPA', capa_action: 'CAPA action', complaint: 'Complaint', change: 'Change',
  recall: 'Recall', review_action: 'Management review action', qms_todo: 'Quality system to-do', reading: 'Document to read', signature: 'Document to sign', environment: 'Temperature and humidity report', doc_request: 'Document change request to approve', calibration: 'Calibration due' }
const NOTE = { task: 'To approve', cc: 'Copied to you', approved: 'Your form was approved', rejected: 'Your form was rejected',
  returned: 'Your form was sent back', reminder: 'Overdue: to approve', escalated: 'Overdue in your team' }

async function load() { try { v.value = await api('/api/todo') } catch (e) { error.value = e.message } }
onMounted(load)
async function readAll() { try { v.value.notices = await api('/api/notices/read', { method: 'POST', body: {} }) } catch (e) { error.value = e.message } }
async function emailMe(on) { try { v.value.notices = await api('/api/notices/email-me', { method: 'POST', body: { on } }) } catch (e) { error.value = e.message } }
const when = (s) => (s ? s.slice(0, 16).replace('T', ' ') : '')
</script>

<template>
  <PageTop :title="t('To do')" />
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <template v-if="v">
    <section data-help="todo-list" class="wq-panel mb-5 p-5">
      <h2 class="mb-2 text-lg font-semibold">{{ t('Waiting on me') }} ({{ v.items.length }})</h2>
      <p v-if="!v.items.length" class="wq-muted">{{ t('Nothing is waiting on you.') }}</p>
      <div v-else class="overflow-x-auto"><table class="wq-table text-sm">
        <thead><tr><th>{{ t('Due') }}</th><th>{{ t('Kind of work') }}</th><th>{{ t('Number') }}</th><th>{{ t('Title') }}</th></tr></thead>
        <tbody><tr v-for="(x, i) in v.items" :key="i">
          <td :class="x.overdue ? 'font-medium text-ink-red-6' : ''">{{ x.due || '—' }}<span v-if="x.overdue"> · {{ t('overdue') }}</span></td>
          <td>{{ t(SRC[x.source]) }}<span v-if="x.on_behalf_of" class="wq-muted"> · {{ t('for') }} {{ x.on_behalf_of }}</span></td>
          <td><RouterLink :to="x.link" class="wq-link font-medium">{{ x.ref }}</RouterLink></td>
          <td>{{ x.title }}</td>
        </tr></tbody></table></div>
      <p class="mt-3 text-sm"><RouterLink to="/forms" class="wq-link">{{ t('Forms I started, copied to me and decided') }}</RouterLink></p>
    </section>
    <section data-help="notices" class="wq-panel p-5">
      <div class="mb-2 flex flex-wrap items-center gap-3">
        <h2 class="text-lg font-semibold">{{ t('Notices') }}</h2>
        <Badge v-if="v.notices.unread" theme="blue" :label="String(v.notices.unread)" />
        <Button v-if="v.notices.unread" size="sm" :label="t('Mark all as read')" @click="readAll" />
        <label v-if="v.notices.email_on" class="ms-auto flex items-center gap-1 text-sm"><input type="checkbox" :checked="!v.notices.opted_out" @change="emailMe($event.target.checked)">{{ t('Email me too') }}</label>
      </div>
      <p v-if="!v.notices.notices.length" class="wq-muted">{{ t('None.') }}</p>
      <ul class="text-sm">
        <li v-for="n in v.notices.notices" :key="n.id" class="border-b border-outline-gray-1 py-1.5 last:border-0" :class="n.read_at ? 'text-ink-gray-6' : 'font-medium'">
          {{ when(n.created_at) }} · {{ t(NOTE[n.kind]) }} · <RouterLink :to="n.link" class="wq-link">{{ n.ref_name }}</RouterLink> {{ n.title }}
        </li>
      </ul>
    </section>
  </template>
</template>
