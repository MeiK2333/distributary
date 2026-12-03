import { createRouter, createWebHistory } from 'vue-router'
import HomeView from '@/views/HomeView.vue'
import ProblemsView from '@/views/ProblemsView.vue'
import ProblemDetailView from '@/views/ProblemDetailView.vue'

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', name: 'home', component: HomeView },
    { path: '/problems', name: 'problems', component: ProblemsView },
    { path: '/problems/:displayId', name: 'problem-detail', component: ProblemDetailView },
  ],
})

export default router
