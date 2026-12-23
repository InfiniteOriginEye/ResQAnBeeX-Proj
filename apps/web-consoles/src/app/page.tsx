import React from 'react';

export default function RootConsolePortal() {
  return (
    <main className="min-h-screen bg-slate-900 text-slate-100 p-8">
      <header className="border-b border-slate-700 pb-4 mb-8">
        <h1 className="text-3xl font-bold tracking-tight">ResQAnBeeX — Swarm Command & Control (SC&C)</h1>
        <p className="text-slate-400 mt-1">Unified Multi-Tenant Disaster Response Platform</p>
      </header>
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="p-6 bg-slate-800 rounded-lg border border-slate-700">
          <h2 className="text-xl font-semibold mb-2">Tier 0: NDMA Apex</h2>
          <p className="text-sm text-slate-400 mb-4">National multi-state overview, intervention ladder, and audit portals.</p>
          <a href="/ndma/apex" className="text-blue-400 hover:underline text-sm">Open NDMA Apex Console &rarr;</a>
        </div>
        <div className="p-6 bg-slate-800 rounded-lg border border-slate-700">
          <h2 className="text-xl font-semibold mb-2">Tier 1: State & District</h2>
          <p className="text-sm text-slate-400 mb-4">SDMA Commissioner, SEOC Duty & Mission Officers, and DEOC Desks.</p>
          <a href="/state/duty" className="text-blue-400 hover:underline text-sm">Open SEOC Operations &rarr;</a>
        </div>
        <div className="p-6 bg-slate-800 rounded-lg border border-slate-700">
          <h2 className="text-xl font-semibold mb-2">Tier 2: Base Camp Edge</h2>
          <p className="text-sm text-slate-400 mb-4">Incident Commander, Swarm, Rescue, Route, and Comms consoles.</p>
          <a href="/camp/ic" className="text-blue-400 hover:underline text-sm">Open Base Camp Console &rarr;</a>
        </div>
      </div>
    </main>
  );
}
