import { NavLink, Outlet } from 'react-router'

export function FleetLayout() {
  const navClass = 'flex min-h-11 items-center rounded-lg px-3 text-slate-300 hover:bg-slate-800 aria-[current=page]:bg-slate-700 aria-[current=page]:text-white'

  return (
    <>
      <nav aria-label="Панель главного механика" className="flex flex-wrap gap-1 border-b border-slate-700 pb-2">
        <NavLink to="/fleet" end className={navClass}>Сводка парка</NavLink>
        <NavLink to="/fleet/costs" className={navClass}>Затраты</NavLink>
        <NavLink to="/fleet/audit" className={navClass}>Журнал агента</NavLink>
      </nav>
      <Outlet />
    </>
  )
}
