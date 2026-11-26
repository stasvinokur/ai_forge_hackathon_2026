import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router'
import { AuthProvider } from '../application/auth'
import type { MechanicApi } from '../application/ports'
import { createMechanicApi } from '../infrastructure/api/mechanicApi'
import { AuthGuard } from '../presentation/components/AuthGuard'
import { UserMenu } from '../presentation/components/UserMenu'
import { ConsentPage } from '../presentation/pages/common/ConsentPage'
import { LoginPage } from '../presentation/pages/common/LoginPage'
import { FleetPage } from '../presentation/pages/fleet/FleetPage'
import { VehiclePage } from '../presentation/pages/mechanic/VehiclePage'
import { VehicleSelectPage } from '../presentation/pages/mechanic/VehicleSelectPage'

const mechanicApi = createMechanicApi()

export function App({ api = mechanicApi }: { api?: MechanicApi }) {
  const [queryClient] = useState(() => new QueryClient())
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider api={api}>
        <BrowserRouter>
          <div className="mx-auto grid max-w-lg gap-5 px-4 py-5 sm:px-6 sm:py-8">
            <header className="grid gap-4">
              <div className="flex items-center gap-3 font-semibold">
                <img src="/icon-192.png" alt="" className="size-9 rounded-lg" />
                Цифровой механик
              </div>
              <UserMenu />
            </header>
            <Routes>
              <Route element={<AuthGuard access="login" />}>
                <Route path="/login" element={<LoginPage />} />
              </Route>
              <Route element={<AuthGuard access="consent" />}>
                <Route path="/consent" element={<ConsentPage />} />
              </Route>
              <Route element={<AuthGuard access="mechanic" />}>
                <Route path="/mechanic" element={<VehicleSelectPage api={api} />} />
                <Route path="/mechanic/:vehicleId" element={<VehiclePage api={api} />} />
              </Route>
              <Route element={<AuthGuard access="chief" />}>
                <Route path="/fleet" element={<FleetPage />} />
              </Route>
              <Route path="*" element={<AuthGuard access="start" />} />
            </Routes>
          </div>
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  )
}
