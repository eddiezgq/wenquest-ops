<script setup>
// One first article of a delivery (ADR-0070): the inspections it stands on, the numbers Quality needs, the verdict.
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import Trail from '../ui/Trail.vue'
import { api } from '../api'
import { t } from '../i18n'

const route = useRoute()
const v = ref(null)
const f = ref({ reasons: [], note: '', refs: {}, risk_in: [], risk_note: '' })
const x = ref({ verdict: '', comments: '', password: '', reason: '' })
const error = ref('')
const done = ref('')
const V = { approved: 'green', conditional: 'amber', rejected: 'red' }
const open = computed(() => v.value?.status === 'open')
const mine = computed(() => v.value?.inspections.some((i) => i.signed_by === v.value.me))
const failed = computed(() => v.value?.inspections.some((i) => i.result === 'reject'))
function set(r) { v.value = r; f.value = JSON.parse(JSON.stringify({ reasons: r.reasons, note: r.note, refs: r.refs, risk_in: r.risk_in, risk_note: r.risk_note })) }
async function load() { error.value = ''; try { set(await api(`/api/first-lots/${route.params.id}`)) } catch (e) { error.value = e.message } }
watch(() => route.params.id, load, { immediate: true })
async function call(what, body, message) {
  error.value = ''; done.value = ''
  try { set(await api(`/api/first-lots/${v.value.id}${what}`, { method: what ? 'POST' : 'PUT', body })); done.value = message; x.value.password = '' } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :title="v ? `${v.name} ${v.supplier}` : t('First article')" :crumbs="[{ label: t('First articles of deliveries'), to: '/quality/first-lots' }]">
    <Badge v-if="v?.verdict" size="lg" :theme="V[v.verdict]" :label="v.names.verdicts[v.verdict]" /><Badge v-else-if="v" size="lg" theme="amber" :label="t(v.status)" />
    <a v-if="v" :href="`/api/first-lots/${v.id}/report.pdf`" target="_blank" class="wq-link text-sm">{{ t('Report (PDF)') }}</a>
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>
  <template v-if="v">
    <p v-if="v.differs.length" class="mb-4 rounded-3 bg-surface-amber-1 px-3 py-2 text-base text-ink-amber-8">{{ t('The verdict and the decision on the lot differ: {list}.', { list: v.differs.join(', ') }) }}</p>
    <section data-help="first-lot-inspections" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('Inspections') }}<span v-if="v.po_no" class="ms-2 text-sm font-normal text-ink-gray-5">{{ t('Purchase order') }} {{ v.po_no }}</span></h2>
      <div class="overflow-x-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Number') }}</th><th>{{ t('Item') }}</th><th>{{ t('Lot') }}</th><th>{{ t('Sample') }}</th><th>{{ t('Result') }}</th><th>{{ t('Inspector') }}</th><th>{{ t('Nonconformance') }}</th></tr></thead>
        <tbody><tr v-for="i in v.inspections" :key="i.id"><td><RouterLink :to="`/quality/iqc/${i.id}`" class="wq-link">{{ i.name }}</RouterLink></td><td>{{ i.item_code }}</td><td>{{ i.lot_no }}</td><td>{{ i.layered ? i.layer_n : i.n }}</td>
          <td><Badge v-if="i.result" :theme="i.result === 'accept' ? 'green' : 'red'" :label="i.result === 'accept' ? t('pass') : t('fail')" /><span v-else class="text-ink-gray-5">{{ t('not signed') }}</span></td><td>{{ i.signed_by }}</td>
          <td><RouterLink v-if="i.ncr_id" :to="`/quality/ncr/${i.ncr_id}`" class="wq-link">{{ i.ncr }}</RouterLink></td></tr></tbody></table></div>
      <Button v-if="open && v.can_edit && v.more" class="mt-3" :label="t('Add {n} more inspections of this purchase order', { n: v.more })" @click="call('/add', {}, t('Added.'))" />
    </section>
    <section data-help="first-lot-facts" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('Why it is a first article') }}</h2>
      <fieldset :disabled="!open || !v.can_edit">
        <div class="grid gap-1 text-sm sm:grid-cols-2 lg:grid-cols-3"><label v-for="(name, k) in v.names.reasons" :key="k" class="flex items-center gap-2"><input v-model="f.reasons" type="checkbox" :value="k" class="form-checkbox">{{ name }}</label></div>
        <input v-if="f.reasons.includes('other') || f.note" v-model="f.note" class="wq-input mt-2 w-full" :placeholder="t('What the other reason is')">
        <h3 class="mb-1 mt-4 text-base font-medium">{{ t('Numbers of related records') }}</h3>
        <div class="grid gap-3 md:grid-cols-4"><label v-for="(name, k) in v.names.refs" :key="k" class="wq-field">{{ name }}<input v-model="f.refs[k]" class="wq-input"></label></div>
        <h3 class="mb-1 mt-4 text-base font-medium">{{ t('Where the risk was assessed') }}</h3>
        <div class="flex flex-wrap gap-4 text-sm"><label v-for="(name, k) in v.names.risk_in" :key="k" class="flex items-center gap-2"><input v-model="f.risk_in" type="checkbox" :value="k" class="form-checkbox">{{ name }}</label></div>
        <input v-if="f.risk_in.includes('other') || f.risk_note" v-model="f.risk_note" class="wq-input mt-2 w-full" :placeholder="t('Where')">
        <Button v-if="open && v.can_edit" class="mt-3" :label="t('Save')" @click="call('', f, t('Saved.'))" />
      </fieldset>
    </section>
    <section v-if="open" data-help="first-lot-verdict" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('Verdict of Quality') }}</h2>
      <p v-if="v.missing.length" class="mb-3 text-sm text-ink-gray-7">{{ t('Still needed: {list}.', { list: v.missing.join('; ') }) }}</p>
      <p v-if="mine" class="wq-muted">{{ t('You inspected some of it; someone else decides.') }}</p>
      <template v-else-if="v.can_decide">
        <div class="mb-3 flex flex-wrap gap-4 text-base"><label v-for="(name, k) in v.names.verdicts" :key="k" class="flex items-center gap-2" :class="k === 'approved' && failed ? 'text-ink-gray-4' : ''"><input v-model="x.verdict" type="radio" :value="k" :disabled="k === 'approved' && failed">{{ name }}</label></div>
        <label class="wq-field">{{ t('Comments: the conditions, or why it is rejected') }}<textarea v-model="x.comments" rows="2" class="wq-input" /></label>
        <div class="mt-3 flex gap-2"><input v-model="x.password" type="password" class="wq-input w-44" :placeholder="t('Your password')" autocomplete="current-password"><Button variant="solid" :label="t('Decide (sign)')" :disabled="!x.password || !x.verdict || !!v.missing.length" @click="call('/decide', { verdict: x.verdict, comments: x.comments, password: x.password }, t('Decided and signed.'))" /></div>
        <p class="wq-muted mt-2">{{ t('It neither releases nor rejects the lot: that is decided on each inspection.') }}</p>
      </template>
      <p v-else class="wq-muted">{{ t('Quality decides.') }}</p>
      <details v-if="v.can_decide" class="mt-4"><summary class="cursor-pointer text-sm text-ink-gray-7">{{ t('Opened by mistake') }}</summary><div class="mt-2 flex gap-2"><input v-model="x.reason" class="wq-input w-80" :placeholder="t('Why')"><Button :label="t('Void')" :disabled="!x.reason.trim()" @click="call('/void', { reason: x.reason }, t('Void.'))" /></div></details>
    </section>
    <section v-else class="wq-panel mb-5 p-5"><p v-if="v.verdict" class="text-base"><b>{{ v.names.verdicts[v.verdict] }}</b> ({{ v.decided_by }})</p><p v-if="v.comments" class="mt-1 whitespace-pre-line text-base">{{ v.comments }}</p><p v-if="v.void_reason">{{ v.void_reason }}</p></section>
    <h2 class="wq-h2 mt-6">{{ t('Signatures') }}</h2>
    <Trail :items="v.signatures" kind="signatures" />
    <h2 class="wq-h2 mt-6">{{ t('History') }}</h2>
    <Trail :items="v.history" />
  </template>
</template>
