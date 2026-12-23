<script setup>
// What the sidebar shows and which first page people see (ADR-0063). Hiding an item changes no permission: links to
// its page still work.
import { computed, inject, ref } from 'vue'
import { Button } from 'frappe-ui'
import PageTop from '../ui/PageTop.vue'
import { api } from '../api'
import { t } from '../i18n'
import { FIXED, GROUPS, MENU, NOT_FOR_TRADE, mayShow } from '../ui/menu'

const ws = inject('workspace')
const hidden = ref(new Set(ws.value.hidden || []))
const home = ref('auto'), error = ref(''), done = ref(''), busy = ref(false)
const can = (p) => ws.value.user.permissions.includes(p)
const HOME = { auto: 'By itself: the business page once orders or deliveries are read from ERPNext, else the quality page', quality: 'The quality page', business: 'The business page' }
const groups = computed(() => Object.keys(GROUPS).map((key) => ({ key, items: MENU.filter((x) => x.group === key && mayShow(x, { can, hasQ: !ws.value.installed || ws.value.installed.includes('quality'), modules: ws.value.modules })) })).filter((g) => g.items.length))
const flip = (r) => { const s = new Set(hidden.value); s.has(r) ? s.delete(r) : s.add(r); hidden.value = s }
api('/api/home-setting').then((r) => { home.value = r.home }).catch((e) => { error.value = e.message })
const put = (key, value) => api('/api/overview/settings', { method: 'POST', body: { key, value } })
async function save() {
  error.value = ''; done.value = ''; busy.value = true
  try { await put('hidden', [...hidden.value]); await put('home', home.value); ws.value = await api('/api/workspace'); done.value = t('Saved for everyone in the company.') } catch (e) { error.value = e.message } finally { busy.value = false }
}
</script>

<template>
  <PageTop :title="t('Choose the menu')"><Button variant="solid" :loading="busy" :disabled="!ws.can_configure" :label="t('Save')" @click="save" /></PageTop>
  <p v-if="error" class="wq-error mb-4" role="alert">{{ error }}</p>
  <p v-if="done" class="mb-4 rounded-3 border border-outline-green-3 bg-surface-green-2 px-3 py-2 text-base text-ink-green-7" role="status">{{ done }}</p>
  <p class="mb-4 max-w-3xl text-base text-ink-gray-7">{{ t('Untick what your company does not use. Nothing is deleted and no permission changes: links to a hidden page still work.') }}</p>
  <div data-help="menu-presets" class="mb-5 flex flex-wrap gap-2"><Button :label="t('For a company that buys and sells')" @click="hidden = new Set(NOT_FOR_TRADE)" /><Button :label="t('Show everything')" @click="hidden = new Set()" /></div>
  <div data-help="menu-items" class="mb-6 grid max-w-5xl gap-4 md:grid-cols-3">
    <fieldset v-for="g in groups" :key="g.key" class="wq-panel p-4"><legend class="sr-only">{{ g.key === 'day' ? t('Every day') : t(GROUPS[g.key]) }}</legend>
      <h2 class="wq-h2">{{ g.key === 'day' ? t('Every day') : t(GROUPS[g.key]) }}</h2>
      <label v-for="x in g.items" :key="x.route" class="flex items-center gap-2 py-1 text-base text-ink-gray-8"><input type="checkbox" class="form-checkbox" :checked="!hidden.has(x.route)" :disabled="FIXED.includes(x.route)" @change="flip(x.route)"><span :class="x.icon" class="size-4 text-ink-gray-5" aria-hidden="true" />{{ t(x.label) }}</label></fieldset>
  </div>
  <fieldset data-help="menu-home" class="wq-panel max-w-3xl p-4"><h2 class="wq-h2">{{ t('First page') }}</h2>
    <label v-for="(l, k) in HOME" :key="k" class="flex items-start gap-2 py-1 text-base text-ink-gray-8"><input v-model="home" type="radio" name="home" :value="k" class="mt-1">{{ t(l) }}</label></fieldset>
</template>
