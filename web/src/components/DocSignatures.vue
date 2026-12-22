<script setup>
// A document approved by several people (ADR-0047): naming who signs a draft, and the signatures of the current round.
import { computed, inject, ref, watch } from 'vue'
import { Badge, Button } from 'frappe-ui'
import { api } from '../api'
import { t } from '../i18n'

const props = defineProps({ d: { type: Object, required: true }, canEdit: Boolean, unsaved: Boolean })
const emit = defineEmits(['changed'])
const ws = inject('workspace')
const me = computed(() => ws.value?.user.email)
const a = computed(() => props.d.approval)
const error = ref(''), done = ref(''), busy = ref(false)
const f = ref({ author: '', final: '', stand_in: '', experts: [], password: '', effective_on: '', reason: '' })
// start from the last round, so a document sent back does not need everything again
watch(() => props.d.id, () => {
  const last = a.value.slots
  const fin = last.find((s) => ['quality', 'independent'].includes(s.role))
  f.value.author = a.value.author || props.d.confirmed_by || ''
  f.value.final = fin?.email || ''
  f.value.experts = last.filter((s) => s.role === 'expert').map((s) => ({ email: s.email, what: s.what }))
}, { immediate: true })
const own = computed(() => a.value.signers.quality.includes(f.value.author))         // Quality wrote it
const finals = computed(() => {
  const q = own.value ? [] : a.value.signers.quality.map((e) => ({ e, l: t('{who}, Quality', { who: e }) }))
  const taken = new Set(q.map((x) => x.e))
  return [...q, ...a.value.signers.independent.filter((e) => e !== f.value.author && !taken.has(e)).map((e) => ({ e, l: t('{who}, independent reviewer', { who: e }) }))]
})
watch(finals, (l) => { if (!l.some((x) => x.e === f.value.final)) f.value.final = l[0]?.e || '' }, { immediate: true })
const standsIn = computed(() => !own.value && f.value.final && !a.value.signers.quality.includes(f.value.final))
const mine = computed(() => props.d.status === 'in_review' && a.value.slots.find((s) => s.email === me.value && !s.signed_at))
const others = computed(() => a.value.slots.filter((s) => !s.signed_at && s.email !== me.value).length)
const last = computed(() => ['quality', 'independent'].includes(mine.value?.role))
async function call(path, body, message) {
  error.value = ''; done.value = ''; busy.value = true
  try { emit('changed', await api(`/api/docs/${props.d.id}/${path}`, { method: 'POST', body })); done.value = message; f.value.reason = '' }
  catch (e) { error.value = e.message } finally { busy.value = false; f.value.password = '' }
}
const submit = () => call('submit', { author: f.value.author, final: f.value.final, stand_in: standsIn.value ? f.value.stand_in : '', experts: f.value.experts }, t('Sent for approval. The people named find it in their to-do list.'))
const sign = () => call('sign', { password: f.value.password, effective_on: last.value ? f.value.effective_on || undefined : undefined }, t('Signed.'))
</script>

<template>
  <section class="wq-panel mt-5 p-5" data-help="doc-signatures">
    <h2 class="wq-h2">{{ t('Approval') }}</h2>
    <p v-if="error" class="wq-error mb-3" role="alert">{{ error }}</p>
    <p v-if="done" class="wq-muted mb-3" role="status">{{ done }}</p>

    <template v-if="d.status === 'draft' && canEdit">
      <p class="wq-muted mb-3 max-w-3xl">{{ t('Name who signs. Quality signs last, and then the document takes effect. If the author is the one who signs for Quality, an independent reviewer signs instead.') }}</p>
      <div class="grid max-w-3xl gap-3 md:grid-cols-2">
        <label class="wq-field">{{ t('Author') }}<select v-model="f.author" class="wq-select"><option value="">{{ t('Choose…') }}</option><option v-for="p in d.people" :key="p">{{ p }}</option></select></label>
        <label class="wq-field">{{ t('Signs last') }}<select v-model="f.final" class="wq-select"><option v-if="!finals.length" value="">{{ t('nobody is qualified') }}</option><option v-for="p in finals" :key="p.e" :value="p.e">{{ p.l }}</option></select></label>
      </div>
      <label v-if="standsIn" class="wq-field mt-3 max-w-3xl">{{ t('Why Quality does not sign') }}<input v-model="f.stand_in" class="wq-input"></label>
      <fieldset class="mt-4 max-w-3xl">
        <legend class="mb-1 text-sm text-ink-gray-6">{{ t('Others who must agree') }}</legend>
        <div v-for="(x, n) in f.experts" :key="n" class="mb-2 flex flex-wrap items-center gap-2">
          <select v-model="x.email" class="wq-select" :aria-label="t('Person')"><option value="">{{ t('Choose…') }}</option><option v-for="p in d.people" :key="p">{{ p }}</option></select>
          <input v-model="x.what" class="wq-input w-56" :placeholder="t('Responsible for, e.g. warehouse')" :aria-label="t('Responsible for')">
          <Button size="sm" variant="ghost" :label="t('Remove')" @click="f.experts.splice(n, 1)" />
        </div>
        <Button size="sm" :label="t('Add a person')" @click="f.experts.push({ email: '', what: '' })" />
      </fieldset>
      <Button class="mt-4" variant="solid" icon-left="lucide-send" :loading="busy" :disabled="unsaved || !f.author || !f.final || (standsIn && !f.stand_in.trim())" :label="t('Send for approval')" @click="submit" />
      <span v-if="unsaved" class="wq-muted ms-2">{{ t('Save the changes first.') }}</span>
    </template>

    <template v-else>
      <table class="wq-table mb-4 text-sm"><thead><tr><th>{{ t('Signs as') }}</th><th>{{ t('Person') }}</th><th>{{ t('Signature') }}</th></tr></thead>
        <tbody><tr v-for="s in a.slots" :key="s.id"><td>{{ s.role_name }}<span v-if="s.what" class="text-ink-gray-5"> · {{ s.what }}</span></td><td>{{ s.name || s.email }}</td>
          <td><Badge :theme="s.signed_at ? 'green' : 'amber'" :label="s.signed_at ? t('signed {date}', { date: s.signed_at.slice(0, 10) }) : t('to sign')" /></td></tr></tbody></table>
      <form v-if="mine && !(last && others)" class="flex flex-wrap items-end gap-2" @submit.prevent="sign">
        <label v-if="last" class="wq-field">{{ t('Takes effect on') }}<input v-model="f.effective_on" type="date" class="wq-input w-44"></label>
        <label class="wq-field">{{ t('Your password to sign') }}<input v-model="f.password" type="password" class="wq-input w-56" autocomplete="current-password"></label>
        <Button type="submit" variant="solid" icon-left="lucide-pen-line" :loading="busy" :disabled="!f.password" :label="t('Sign')" />
        <p v-if="last" class="wq-muted w-full">{{ t('Leave the day empty for today. A later day leaves time for people to read it; the revision in effect stays until then.') }}</p>
      </form>
      <p v-else-if="mine" class="wq-muted">{{ t('You sign last, once the others have signed.') }}</p>
      <form v-if="d.status === 'in_review' && (mine || canEdit)" class="mt-3 flex flex-wrap items-center gap-2" @submit.prevent="call('send-back', { reason: f.reason }, t('Sent back as a draft.'))">
        <input v-model="f.reason" class="wq-input w-80 max-w-full" :placeholder="t('What needs to change')" :aria-label="t('What needs to change')">
        <Button type="submit" :label="t('Send back')" :disabled="!f.reason.trim()" />
      </form>
    </template>
  </section>
</template>
