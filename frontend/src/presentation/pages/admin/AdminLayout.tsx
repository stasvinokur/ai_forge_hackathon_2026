import { NavLink, Outlet } from 'react-router'
import { AppHeader } from '../../components/AppHeader'
import { UserMenu } from '../../components/UserMenu'

const links = [
  { to: '/admin', label: 'Сигналы', end: true },
  { to: '/admin/requests', label: 'Журнал запросов' },
  { to: '/admin/summary', label: 'Сводка' },
  { to: '/admin/access', label: 'Посещения' },
]

export function AdminLayout() {
  return (
    <div className="mx-auto grid w-full min-w-0 max-w-6xl gap-4 px-4 py-5 sm:gap-5 sm:px-6 sm:py-8">
      <AppHeader><UserMenu /></AppHeader>
      <h1 className="display-heading text-xl font-bold sm:text-2xl">Администрирование</h1>
      <nav aria-label="Разделы администратора" className="flex min-w-0 flex-wrap gap-1 border-b border-line-soft">
        {links.map(({ to, label, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) => `inline-flex min-h-11 items-center border-b-2 px-2.5 text-sm font-bold sm:px-4 ${isActive ? 'border-accent text-accent' : 'border-transparent text-muted hover:text-text'}`}
          >{label}</NavLink>
        ))}
      </nav>
      <Outlet />
    </div>
  )
}
