<script setup>
// The app frame (ADR-0013): Frappe's desktop shell with a sidebar like ERPNext's. Each page puts its own header
// (ui/PageTop.vue).
import { computed, onMounted, provide, ref } from 'vue'
import { useRoute } from 'vue-router'
import {
  Avatar, DesktopShell, FrappeUIProvider, Sidebar, SidebarHeader,
  SidebarItem, SidebarLabel,
} from 'frappe-ui'
import SidebarToggle from './components/SidebarToggle.vue'
import { api } from './api'
import { setCurrency } from './format'
import { lang, setLang, t, useCompanyLanguage } from './i18n'
import Tour from './components/Tour.vue'
import ChatPanel from './components/ChatPanel.vue'
import FeedbackButton from './components/FeedbackButton.vue'
import { GROUPS, MENU, mayShow } from './ui/menu'

const route = useRoute()
const ws = ref(null)
const error = ref('')
const touring = ref(false)
const tourSteps = ref(null)
const tourName = ref('')
provide('workspace', ws)
// no steps: the guided tour; a help topic passes its own (ADR-0019)
const startTour = (steps = null, name = '') => { tourSteps.value = steps; tourName.value = name; touring.value = false; setTimeout(() => { touring.value = true }) }
provide('startTour', startTour)
// the AI chat panel on every page (ADR-0021); the Assistant page opens a past conversation in it
const chatOpen = ref(false)
const chat = ref(null)
provide('openChat', (id) => chat.value?.openChat(id))
// the help videos are recorded by driving the same tours (ADR-0019 item 7, .github/scripts/help_tours.py)
window.wqoTour = startTour
const TOUR_KEY = 'wqo-tour-done'
function tourDone() {
  touring.value = false
  if (tourSteps.value) return
  try { localStorage.setItem(TOUR_KEY, '1') } catch { /* the tour just shows again next time */ }
}

onMounted(async () => {
  try {
    ws.value = await api('/api/workspace')
    setCurrency(ws.value.currency)
    useCompanyLanguage(ws.value.language)
    // the tour starts by itself only on the first visit to the dashboard
    try { touring.value = location.pathname === '/' && !localStorage.getItem(TOUR_KEY) } catch { touring.value = false }
  } catch (e) {
    error.value = e.message
  }
})

async function signOut() {
  await fetch('/api/logout', { method: 'POST' })
  location.href = '/login'
}

const can = (p) => ws.value?.user.permissions.includes(p)
// what is installed (ADR-0039): the quality pages only where 问渠质量 is installed; older hubs do not say, so all
const hasQ = computed(() => !ws.value?.installed || ws.value.installed.includes('quality'))
const shown = computed(() => Object.keys(GROUPS).map((key) => ({ key, items: MENU.filter((x) => x.group === key && mayShow(x, { can, hasQ: hasQ.value, modules: ws.value?.modules }) && !ws.value?.hidden?.includes(x.route)) })).filter((g) => g.items.length))
const menu = computed(() => [
  { label: t('My account'), icon: 'lucide-user', route: '/account' },
  { label: t('Help'), icon: 'lucide-circle-help', route: '/help' },
  ...(ws.value?.can_configure ? [{ label: t('Choose the menu'), icon: 'lucide-list-filter', route: '/menu' }] : []),
  { label: t('Take the guided tour'), icon: 'lucide-map', onClick: () => startTour() },
  { label: lang.value === 'zh' ? 'English' : '中文', icon: 'lucide-languages', onClick: () => setLang(lang.value === 'zh' ? 'en' : 'zh') },
  { label: t('Sign out'), icon: 'lucide-log-out', onClick: signOut },
])
</script>

<template>
  <FrappeUIProvider>
    <div v-if="error && !ws" class="p-8 text-base text-ink-red-7">{{ error }}</div>
    <RouterView v-if="ws && route.meta.bare" />
    <DesktopShell v-else-if="ws">
      <template #sidebar>
        <Sidebar class="bg-surface-sidebar border-e border-outline-gray-1">
          <SidebarHeader :title="ws.company" :subtitle="ws.demo ? t('Fictional demo') : 'WenQuest Ops'" :menu-items="menu" />
          <div class="flex-1 overflow-y-auto">
            <template v-for="g in shown" :key="g.key">
              <SidebarLabel v-if="g.key !== 'day'" divider>{{ t(GROUPS[g.key]) }}</SidebarLabel>
              <SidebarItem v-for="x in g.items" :key="x.route" :label="t(x.label)" :icon="x.icon" :route="x.route" :active="x.route === '/' ? route.path === '/' : undefined" />
            </template>
            <SidebarItem v-if="ws.erp_url" label="ERPNext" icon="lucide-external-link" :href="ws.erp_url + '/login'"
                         target="_blank" rel="noopener" />
          </div>
          <SidebarItem :label="ws.user.name" route="/account" :title="t('My account')">
            <template #prefix><Avatar :label="ws.user.name" size="sm" /></template>
          </SidebarItem>
          <div class="flex items-center justify-between">
            <SidebarToggle />
            <span class="px-2 text-xs text-ink-gray-4">v{{ ws.version }}</span>
          </div>
        </Sidebar>
      </template>

      <main class="page">
        <!-- a first password someone else set (ADR-0025 25d) -->
        <div v-if="ws.user.must_change && route.path !== '/account'" class="m-4 rounded border border-outline-amber-2 bg-surface-amber-1 p-3 text-base">
          {{ t('Your password was set for you. Please change it now.') }}
          <RouterLink to="/account" class="wq-link ml-2">{{ t('Change my password') }}</RouterLink>
        </div>
        <!-- a trial account in the shared demo company (ADR-0027) -->
        <div v-if="ws.user.source === 'trial'" class="m-4 rounded border border-outline-gray-3 bg-surface-gray-2 p-3 text-base">
          {{ t('This is a shared demo company for trying the system: other people use it too and it goes back to its demo data every night. Please do not enter real company data. To try it with your own data, reply to the email you received and ask for your own pilot company.') }}
          <span v-if="ws.user.expires" class="ml-1">{{ t('Your trial ends on {date}.', { date: ws.user.expires }) }}</span>
        </div>
        <RouterView />
      </main>
      <FeedbackButton :beside="can('ai:use')" />
      <Tour v-if="touring" :permissions="ws.user.permissions" :steps="tourSteps" :name="tourName" @done="tourDone" />
      <ChatPanel v-if="can('ai:use')" ref="chat" v-model:open="chatOpen" />
    </DesktopShell>
  </FrappeUIProvider>
</template>
