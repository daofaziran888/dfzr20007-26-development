import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import BottleHandoverView from '@/views/BottleHandoverView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/bottle_handover', name: 'bottle_handover', component: BottleHandoverView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
