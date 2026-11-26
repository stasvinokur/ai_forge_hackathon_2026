export function HomePage() {
  return (
    <main className="grid min-h-dvh place-items-center bg-workspace px-5 py-10 text-slate-50">
      <div className="w-full max-w-md rounded-2xl border border-slate-700 bg-slate-800/40 p-6 sm:p-8">
        <img src="/icon-192.png" alt="" className="mb-5 size-12 rounded-xl" />
        <h1 className="text-3xl leading-tight font-semibold">Цифровой механик</h1>
        <p className="mt-3 text-base leading-relaxed text-slate-300">
          Диагностика и обслуживание техники
        </p>
      </div>
    </main>
  )
}
