import { watch } from 'vue'
import { createRouter, createWebHistory } from 'vue-router'
import type { RouteLocation, RouteLocationRaw, RouteRecordRaw } from 'vue-router'
import HomeView from '@/views/HomeView.vue'
import ProblemsView from '@/views/ProblemsView.vue'
import ProblemDetailView from '@/views/ProblemDetailView.vue'
import NotFoundView from '@/views/NotFoundView.vue'
import { i18n } from '@/i18n'
import { setPageTitle } from '@/utils/title'

// meta.title 存 i18n key，afterEach 统一生成 "<页面名> - distributary"；
// 题目详情页的动态标题（题目标题）由视图自行调用 setPageTitle 覆盖
const routes: RouteRecordRaw[] = [
  { path: '/', name: 'home', component: HomeView, meta: { title: 'menu.home' } },
  {
    path: '/problems',
    name: 'problems',
    component: ProblemsView,
    meta: { title: 'problems.title' },
  },
  {
    // :tab 必选，overview 也在路径里；tab 与题面渲染在同一视图内切换
    path: '/problems/:displayId/:tab(overview|tests|generator|validator|solver|checker|attachments|export)',
    name: 'problem-detail',
    component: ProblemDetailView,
    // 加载前的回退标题，加载成功后由视图替换为题目标题
    meta: { title: 'problems.title' },
  },
  {
    // /problems/:displayId 自动跳到 overview
    path: '/problems/:displayId',
    redirect: (to: RouteLocation): RouteLocationRaw => ({
      name: 'problem-detail',
      params: { ...to.params, tab: 'overview' },
    }),
  },
  {
    // 兜底 404：未知路径不再渲染空白页
    path: '/:pathMatch(.*)*',
    name: 'not-found',
    component: NotFoundView,
    meta: { title: 'notFound.title' },
  },
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes,
})

router.afterEach((to, from) => {
  // problem-detail 的标题由视图维护（题目标题）；切 tab 是同一路由内的跳转，不要覆盖，
  // 从其它页面首次进入时仍设置回退标题
  if (to.name === 'problem-detail' && from.name === 'problem-detail') return
  const key = to.meta.title
  setPageTitle(typeof key === 'string' ? i18n.global.t(key) : undefined)
})

// 切换语言时保持标题同步；题目详情页的动态标题由视图内的 watch 处理
watch(
  () => i18n.global.locale.value,
  () => {
    const key = router.currentRoute.value.meta.title
    setPageTitle(typeof key === 'string' ? i18n.global.t(key) : undefined)
  },
)

export default router
