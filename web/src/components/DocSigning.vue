<script setup>
// Who signs documents (ADR-0047): one approver, or the author, the others and Quality; and who may sign for Quality or
// review independently, each with where the appointment or qualification is recorded.
import { inject, computed, onMounted, ref } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const ws = inject('workspace')
const me = computed(() => ws.value?.user.email)
const v = ref(null), error = ref(''), done = ref('')
const f = ref({ email: '', role: 'quality', evidence: '', valid_until: '' }), reason = ref('')
const ROLE = { quality: 'Signs for Quality', independent: 'Independent reviewer' }
onMounted(() => api('/api/doc-signing').then((r) => { v.value = r }).catch((e) => { error.value = e.message }))
async function call(path, body) {
  error.value = ''; done.value = ''
  try { v.value = await api(`/api/doc-signing/${path}`, { method: 'POST', body }); done.value = t('Saved.'); return true } catch (e) { error.value = e.message }
}
async function add() { if (await call('signers', { ...f.value, valid_until: f.value.valid_until || undefined })) f.value = { email: '', role: 'quality', evidence: '', valid_until: '' } }
async function rule() { if (await call('rule', { several: !v.value.several, reason: reason.value })) reason.value = '' }
</script>

<template>
  <section v-if="v" data-help="doc-signing" class="wq-panel mt-5 p-5">
    <h2 class="wq-h2">{{ t('Who signs documents') }}</h2>
    <p v-if="error" class="wq-error mb-2" role="alert">{{ error }}</p><p v-if="done" class="wq-muted mb-2" role="status">{{ done }}</p>
    <p class="mb-3 max-w-3xl text-base text-ink-gray-7">{{ v.several ? t('Several people sign: the author, others who know the subject, and Quality last. When the author is the one who signs for Quality, an independent reviewer signs instead.') : t('One person approves: anyone who may edit documents and did not upload, confirm or send it.') }}</p>
    <div class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Person') }}</th><th>{{ t('Role') }}</th><th>{{ t('Recorded in') }}</th><th>{{ t('Until') }}</th><th /></tr></thead>
      <tbody><tr v-for="s in v.entries" :key="s.id" :class="s.ended_at ? 'text-ink-gray-5' : ''"><td>{{ s.email }}</td><td>{{ t(ROLE[s.role]) }}</td><td>{{ s.evidence }}</td>
        <td>{{ s.valid_until || '—' }}</td>
        <td><Badge v-if="s.ended_at" theme="gray" :label="t('ended {date}', { date: s.ended_at.slice(0, 10) })" /><Button v-else-if="v.can_configure" size="sm" variant="ghost" :label="t('End')" @click="call(`signers/${s.id}/end`)" /></td></tr>
        <tr v-if="!v.entries.length"><td colspan="5" class="wq-muted">{{ t('Nobody named yet.') }}</td></tr></tbody></table></div>
    <template v-if="v.can_configure">
      <form class="mt-3 flex flex-wrap items-end gap-2" @submit.prevent="add">
        <label class="wq-field">{{ t('Person') }}<select v-model="f.email" class="wq-select"><option value="">{{ t('Choose…') }}</option><option v-for="p in v.people.filter((x) => x !== me)" :key="p">{{ p }}</option></select></label>
        <label class="wq-field">{{ t('Role') }}<select v-model="f.role" class="wq-select"><option v-for="(l, k) in ROLE" :key="k" :value="k">{{ t(l) }}</option></select></label>
        <label class="wq-field">{{ t('Recorded in') }}<input v-model="f.evidence" class="wq-input w-64" :placeholder="t('Appointment or qualification record')"></label>
        <label class="wq-field">{{ t('Until (optional)') }}<input v-model="f.valid_until" type="date" class="wq-input"></label>
        <Button type="submit" :label="t('Add')" :disabled="!f.email || !f.evidence.trim()" />
      </form>
      <p class="wq-muted mt-1">{{ t('You cannot name yourself: someone else does.') }}</p>
      <form class="mt-4 flex flex-wrap items-center gap-2" @submit.prevent="rule">
        <input v-model="reason" class="wq-input w-80 max-w-full" :placeholder="t('Reason, e.g. the procedure that asks for it')" :aria-label="t('Reason')">
        <Button type="submit" :disabled="!reason.trim()" :label="v.several ? t('Change to one approver') : t('Change to several signatures')" />
      </form>
    </template>
  </section>
</template>
