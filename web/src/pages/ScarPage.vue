<script setup>
// One request to a supplier for corrective action (ADR-0068): written here, sent by a person as a PDF, the supplier's
// answer entered as it came, accepted or returned and closed by someone who did not enter it.
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { Badge, Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import Trail from '../ui/Trail.vue'
import { api } from '../api'
import { label } from '../ui/themes'
import { t } from '../i18n'

const route = useRoute()
const s = ref(null)
const f = ref({})
const a = ref({})
const x = ref({ on: '', note: '', due: '', password: '', why: '' })
const error = ref('')
const done = ref('')
const ST = { draft: 'gray', sent: 'amber', answered: 'blue', accepted: 'blue', closed: 'green', cancelled: 'gray' }
const EDIT = ['supplier', 'site', 'contact', 'po_no', 'lots', 'issue', 'impact', 'containment', 'due', 'items']
const LONG = ['team', 'problem', 'interim', 'at_risk', 'root_cause', 'corrective', 'corrective_done', 'preventive', 'preventive_done']
const draft = computed(() => s.value?.status === 'draft')
const open = computed(() => s.value && !['closed', 'cancelled'].includes(s.value.status))
const mine = computed(() => s.value?.answers.some((r) => r.entered_by === s.value.me))
const can = (k) => s.value.can_edit && (draft.value || (open.value && ['site', 'contact', 'containment'].includes(k)))
function set(v) {
  s.value = v
  f.value = Object.fromEntries(EDIT.map((k) => [k, k === 'items' ? v.items.map((r) => ({ ...r })) : v[k] ?? '']))
}
const changed = () => Object.fromEntries(EDIT.filter((k) => JSON.stringify(f.value[k]) !== JSON.stringify(s.value[k] ?? '')).map((k) => [k, f.value[k]]))
async function load() { error.value = ''; try { set(await api(`/api/scars/${route.params.id}`)) } catch (e) { error.value = e.message } }
watch(() => route.params.id, load, { immediate: true })
async function call(what, body, message) {
  error.value = ''; done.value = ''
  try {
    set(await api(`/api/scars/${s.value.id}${what}`, { method: what ? 'POST' : 'PUT', body }))
    done.value = message; a.value = {}; x.value = { on: '', note: '', due: '', password: '', why: '' }
  } catch (e) { error.value = e.message }
}
</script>

<template>
  <PageTop :title="s ? `${s.name} ${s.supplier}` : t('Supplier request')" :crumbs="[{ label: t('Quality'), to: '/quality?tab=scars' }]">
    <Badge v-if="s" :theme="ST[s.status]" size="lg" :label="t(label(s.status))" />
    <Badge v-if="s?.late.answer" theme="red" size="lg" :label="t('answer late')" /><Badge v-if="s?.late.containment" theme="red" size="lg" :label="t('containment late')" />
    <a v-if="s" data-help="scar-pdf" :href="`/api/scars/${s.id}/request.pdf`" target="_blank" class="wq-link text-sm">{{ t('PDF for the supplier') }}</a>
  </PageTop>
  <p v-if="error" class="wq-error mb-4">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7">{{ done }}</p>
  <template v-if="s">
    <section data-help="scar-request" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('What the supplier is asked') }}</h2>
      <p v-if="s.ncr || s.capa" class="mb-3 text-sm text-ink-gray-6">{{ t('For') }} <RouterLink v-if="s.ncr" :to="`/quality/ncr/${s.ncr.id}`" class="wq-link me-2">{{ s.ncr.name }}</RouterLink><RouterLink v-if="s.capa" :to="`/quality/capa/${s.capa.id}`" class="wq-link">{{ s.capa.name }}</RouterLink></p>
      <div class="grid gap-3 md:grid-cols-3">
        <label v-for="[k, name] in [['supplier', 'Supplier'], ['site', 'Site'], ['contact', 'Contact'], ['po_no', 'Purchase order'], ['lots', 'Lot numbers']]" :key="k" class="wq-field">{{ t(name) }}<input v-model="f[k]" class="wq-input" :disabled="!can(k)"></label>
        <label class="wq-field">{{ t('Answer due') }}<input v-model="f.due" type="date" class="wq-input" :disabled="!can('due')"></label>
        <label v-for="[k, name] in [['issue', 'What is wrong'], ['impact', 'Possible effect'], ['containment', 'Contained here']]" :key="k" class="wq-field md:col-span-3">{{ t(name) }}<textarea v-model="f[k]" :rows="k === 'issue' ? 6 : 3" class="wq-input" :disabled="!can(k)" /></label>
      </div>
      <div v-if="f.items.length || draft" class="mt-4 max-h-[28rem] overflow-auto"><table class="wq-table text-sm"><thead><tr><th>{{ t('Item') }}</th><th>{{ t('Description') }}</th><th>{{ t('Found defective') }}</th><th v-if="draft && s.can_edit" /></tr></thead>
        <tbody><tr v-for="(r, i) in f.items" :key="i"><template v-if="draft && s.can_edit"><td><input v-model="r.item" class="wq-input w-32"></td><td><input v-model="r.description" class="wq-input w-full min-w-48"></td><td><input v-model="r.defective" class="wq-input w-28"></td><td><Button size="sm" variant="ghost" :label="t('Remove')" @click="f.items.splice(i, 1)" /></td></template>
          <template v-else><td>{{ r.item }}</td><td>{{ r.description }}</td><td>{{ r.defective }}</td></template></tr></tbody></table>
        <Button v-if="draft && s.can_edit" class="mt-2" size="sm" icon-left="lucide-plus" :label="t('Add an item')" @click="f.items.push({ item: '', description: '', defective: '' })" /></div>
      <p v-if="s.sent_on" class="mt-3 text-sm text-ink-gray-7">{{ t('Sent {date} by {name}.', { date: s.sent_on, name: s.sent_by }) }}<template v-if="s.contain_due">{{ ' ' + t('Containment answer due {date}.', { date: s.contain_due }) }}</template><template v-if="s.contained_on">{{ ' ' + t('Containment received {date}.', { date: s.contained_on }) }}</template></p>
      <div v-if="s.can_edit && open" class="mt-4 flex flex-wrap items-end gap-2">
        <Button :label="t('Save')" :disabled="!Object.keys(changed()).length" @click="call('', changed(), t('Saved.'))" />
        <template v-if="draft"><label class="wq-field">{{ t('Sent on') }}<input v-model="x.on" type="date" class="wq-input"></label>
          <Button data-help="scar-send" variant="solid" :label="t('It is sent')" :disabled="!!s.to_send.length || !!Object.keys(changed()).length" @click="call('/send', { on: x.on }, t('Sent. The answer is entered here when it comes.'))" /></template>
      </div>
      <p v-if="draft" class="mt-2 text-sm text-ink-gray-5"><template v-if="s.to_send.length">{{ t('Before it is sent: {list}.', { list: s.to_send.join(', ') }) }}</template><template v-else>{{ t('Send the PDF to the supplier yourself, then choose “It is sent”. What it asks is fixed from then on.') }}</template></p>
    </section>

    <section v-if="s.status === 'sent' && s.can_edit" data-help="scar-answer" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('Enter the supplier\'s answer') }}</h2>
      <p class="wq-muted mb-3">{{ t('As the supplier wrote it. The root cause and the permanent corrective action are needed. Whoever enters it does not accept it.') }}</p>
      <div v-if="!s.contained_on" class="mb-4 flex flex-wrap items-end gap-2"><label class="wq-field">{{ t('Containment received on') }}<input v-model="x.why" type="date" class="wq-input"></label><Button :label="t('Record')" :disabled="!x.why" @click="call('/contained', { on: x.why }, t('Saved.'))" /></div>
      <div class="grid gap-3 md:grid-cols-2">
        <label v-for="(name, k) in s.answer_fields" :key="k" class="wq-field" :class="LONG.includes(k) ? 'md:col-span-2' : ''">{{ name }}<textarea v-if="LONG.includes(k)" v-model="a[k]" rows="2" class="wq-input" /><input v-else v-model="a[k]" class="wq-input"></label>
        <label class="wq-field">{{ t('Answered on') }}<input v-model="x.on" type="date" class="wq-input"></label></div>
      <Button class="mt-3" variant="solid" :label="t('Enter the answer')" :disabled="!a.root_cause || !a.corrective" @click="call('/answer', { data: a, on: x.on }, t('Entered. Someone else accepts or returns it.'))" />
    </section>

    <section v-for="r in [...s.answers].reverse()" :key="r.id" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ t('Answer of {date}', { date: r.answered_on }) }} <Badge v-if="r.decision" :theme="r.decision === 'accepted' ? 'green' : 'amber'" :label="t(r.decision)" /></h2>
      <dl class="wq-dl"><template v-for="(name, k) in s.answer_fields" :key="k"><template v-if="r.data[k]"><dt>{{ name }}</dt><dd class="whitespace-pre-line">{{ r.data[k] }}</dd></template></template></dl>
      <p class="mt-2 text-sm text-ink-gray-6">{{ t('Entered by {name}.', { name: r.entered_by }) }}<template v-if="r.decided_by">{{ ' ' + (r.decision === 'accepted' ? t('Accepted by {name}.', { name: r.decided_by }) : t('Returned by {name}: {note}', { name: r.decided_by, note: r.note })) }}</template></p>
    </section>

    <section v-if="s.can_decide && ['answered', 'accepted'].includes(s.status)" data-help="scar-decide" class="wq-panel mb-5 p-5">
      <h2 class="wq-h2 mt-0">{{ s.status === 'answered' ? t('Accept or return the answer') : t('Close') }}</h2>
      <p v-if="mine" class="wq-muted">{{ t('You entered an answer; someone else decides.') }}</p>
      <template v-else>
        <label class="wq-field">{{ s.status === 'answered' ? t('What is missing (when returned)') : t('How it was shown to work') }}<textarea v-model="x.note" rows="2" class="wq-input" /></label>
        <div class="mt-3 flex flex-wrap items-end gap-2"><input v-model="x.password" type="password" class="wq-input w-44" :placeholder="t('Your password')" autocomplete="current-password">
          <template v-if="s.status === 'answered'"><Button variant="solid" :label="t('Accept (sign)')" :disabled="!x.password" @click="call('/accept', { password: x.password, note: x.note }, t('Accepted.'))" />
            <label class="wq-field">{{ t('New day') }}<input v-model="x.due" type="date" class="wq-input"></label><Button :label="t('Return (sign)')" :disabled="!x.password || !x.note.trim() || !x.due" @click="call('/return', { password: x.password, note: x.note, due: x.due }, t('Returned to the supplier.'))" /></template>
          <Button v-else variant="solid" :label="t('Close (sign)')" :disabled="!x.password || !x.note.trim()" @click="call('/close', { password: x.password, note: x.note }, t('Closed.'))" /></div>
      </template>
    </section>
    <p v-if="s.verification" class="mb-4 text-base">{{ t('Shown to work: {text}', { text: s.verification }) }} <span class="text-ink-gray-5">({{ s.closed_by }})</span></p>
    <details v-if="s.can_edit && ['draft', 'sent'].includes(s.status)" class="mb-5"><summary class="cursor-pointer text-sm text-ink-gray-7">{{ t('Cancel the request') }}</summary>
      <div class="mt-2 flex gap-2"><input v-model="x.note" class="wq-input w-96" :placeholder="t('Why')"><Button :label="t('Cancel the request')" :disabled="!x.note.trim()" @click="call('/cancel', { note: x.note }, t('Cancelled.'))" /></div></details>
    <h2 class="wq-h2 mt-6">{{ t('Signatures') }}</h2>
    <Trail :items="s.signatures" kind="signatures" />
    <h2 class="wq-h2 mt-6">{{ t('History') }}</h2>
    <Trail :items="s.history" />
  </template>
</template>
