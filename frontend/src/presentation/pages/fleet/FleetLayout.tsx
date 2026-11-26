import { Link, NavLink, Outlet, useMatch } from 'react-router'

export function FleetLayout() {
  const costs = useMatch('/fleet/costs')
  const audit = useMatch('/fleet/audit')
  const navClass = 'flex min-h-11 min-w-0 items-center justify-center rounded-[10px] px-1.5 py-1.5 text-center text-sm leading-snug font-bold text-text-2 wrap-anywhere hover:bg-line-soft aria-[current=page]:bg-text aria-[current=page]:text-bg sm:px-4'

  // На широком экране навигация занимает центр строки общей шапки AppFrame.
  return (
    <div className="grid min-w-0 gap-6 pb-6 sm:gap-7 xl:contents xl:[div:has(>&)]:gap-7 xl:[div:has(>&)>header]:[grid-area:1/1] xl:[div:has(>&)>header]:min-h-14 xl:[div:has(>&)>header]:border-0 xl:[div:has(>&)>header]:py-0 xl:[div:has(>&)>header>div]:max-w-[calc(50%_-_14.5rem)]">
      <nav aria-label="Панель главного механика" className="z-10 grid min-w-0 grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)_minmax(0,1fr)] gap-1 rounded-[14px] border border-line bg-panel p-1 sm:flex sm:flex-wrap sm:justify-self-start xl:[grid-area:1/1] xl:place-self-center">
        <Link to="/fleet" aria-current={!costs && !audit ? 'page' : undefined} className={navClass}>Сводка парка</Link>
        <NavLink to="/fleet/costs" className={navClass}>Затраты и закупка</NavLink>
        <NavLink to="/fleet/audit" className={navClass}>Журнал агента</NavLink>
      </nav>
      <Outlet />
    </div>
  )
}
