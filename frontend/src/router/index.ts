import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import InboundApprovalView from '@/views/InboundApprovalView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 入站核准需要字段级判定/证据/修订核对视图，使用专属页面。
    { path: '/inbound_approval', name: 'inbound-approval', component: InboundApprovalView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
