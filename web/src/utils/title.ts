const APP_NAME = 'distributary'

export function pageTitle(page?: string): string {
  return page ? `${page} - ${APP_NAME}` : APP_NAME
}

export function setPageTitle(page?: string): void {
  document.title = pageTitle(page)
}
