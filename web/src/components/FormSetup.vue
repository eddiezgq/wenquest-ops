<script setup>
// The office forms in one step (ADR-0051): tick the ready-made forms, name who approves where nobody is set, sign once.
import { computed, onMounted, ref } from 'vue'
import { Button } from 'frappe-ui'
import { api } from '../api'
import { lang, t } from '../i18n'

const props = defineProps({ me: { type: String, required: true } })
const emit = defineEmits(['done', 'error'])
const s = ref(null), codes = ref([]), first = ref(''), second = ref(''), password = ref(''), busy = ref(false)
const groups = computed(() => (s.value?.templates || []).filter((x) => !x.status).reduce((g, x) => ((g[x.category_label] ||= []).push(x), g), {}))
const left = computed(() => Object.keys(groups.value).length > 0)
async function load() {
  s.value = await api(`/api/forms/setup?lang=${lang.value}`)
  codes.value = s.value.templates.filter((x) => !x.status && x.usual).map((x) => x.code)
  const p = s.value.people, by = (...r) => p.filter((x) => r.some((y) => x.roles.includes(y))).map((x) => x.email)
  first.value = s.value.approvers[0] || by('owner')[0] || p[0]?.email || ''
  second.value = s.value.approvers[1] || [...by('ops_manager'), ...by('quality'), props.me, ...p.map((x) => x.email)].find((e) => e !== first.value) || ''
}
onMounted(() => load().catch((e) => emit('error', e.message)))
async function save() {
  busy.value = true; emit('error', '')
  const pw = password.value; password.value = ''
  try {
    if (left.value && codes.value.length) await api(`/api/forms/setup?lang=${lang.value}`, { method: 'POST', body: { codes: codes.value, approvers: [first.value, second.value], password: pw } })
    else await api('/api/forms/approvers', { method: 'POST', body: { approvers: [first.value, second.value] } })
    await load(); emit('done')
  } catch (e) { emit('error', e.message) } finally { busy.value = false }
}
</script>

<template>
  <form v-if="s" data-help="forms-setup" class="wq-panel mb-5 p-5" @submit.prevent="save">
    <h2 class="mb-1 text-lg font-semibold">{{ t('Set up the office forms') }}</h2>
    <p class="wq-muted mb-4 max-w-3xl">{{ t('Tick the forms you need, say who approves, and sign once. They can be used at once, by everyone with an account. Each form can be changed later as a new version.') }}</p>
    <div v-if="left" class="mb-4 grid gap-x-8 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
      <fieldset v-for="(list, cat) in groups" :key="cat"><legend class="mb-1 font-medium">{{ cat }}</legend>
        <label v-for="x in list" :key="x.code" class="flex items-center gap-2 py-0.5 text-base" :title="x.relates"><input v-model="codes" type="checkbox" class="form-checkbox" :value="x.code">{{ x.label }}</label></fieldset>
    </div>
    <div class="flex flex-wrap items-end gap-3">
      <label class="wq-field">{{ t('Approves when no manager or role is set') }}<select v-model="first" class="wq-select w-60" required><option v-for="p in s.people" :key="p.email" :value="p.email">{{ p.name }}</option></select></label>
      <label class="wq-field">{{ t('Approves that person\'s own forms') }}<select v-model="second" class="wq-select w-60" required><option v-for="p in s.people.filter((x) => x.email !== first)" :key="p.email" :value="p.email">{{ p.name }}</option></select></label>
      <label v-if="left && codes.length" class="wq-field">{{ t('Your password to sign') }}<input v-model="password" type="password" class="wq-input w-52" autocomplete="current-password" required></label>
      <Button type="submit" variant="solid" :loading="busy" :disabled="s.people.length < 2 || !second" :label="left && codes.length ? t('Enable {n} forms', { n: codes.length }) : t('Save')" />
    </div>
    <p v-if="s.people.length < 2" class="wq-muted mt-2">{{ t('Add a second person under People first: nobody approves their own form.') }}</p>
    <p class="wq-muted mt-2 max-w-3xl">{{ t('Who someone reports to is set under People; that person then approves first.') }}</p>
  </form>
</template>
