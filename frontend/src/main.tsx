import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './style.css'

type Mode = 'leaky' | 'fixed'
type Span = {
  name: string
  start_ms: number
  end_ms: number | null
  after_cancel: boolean
  status: string
  input_tokens?: number
  output_tokens?: number
}
type Run = {
  id: string
  mode: Mode
  status: 'running' | 'completed' | 'failed' | 'cancelled'
  source: string
  model: string
  trace_id: string | null
  elapsed_ms: number
  stop_ms: number | null
  spans: Span[]
  metrics: Record<string, number | null>
  result: { decision: string; report: string } | null
  error: string | null
}
const modes: Mode[] = ['leaky', 'fixed']
const steps = ['plan', 'search_issues', 'read_ci_results', 'review', 'inspect_changes',
  'read_release_notes', 'check_dependencies', 'summarize_findings', 'report']
const metrics = [
  ['Post-cancel LLM calls', 'post_cancel_llm_calls'],
  ['Post-cancel tool calls', 'post_cancel_tool_calls'],
  ['Wasted tokens', 'wasted_tokens'],
  ['Wasted cost · est.', 'wasted_cost'],
  ['Time to halt', 'time_to_halt_ms'],
]
function format(key: string, value?: number | null) {
  if (value == null) return '—'
  if (key.includes('cost')) return '$' + value.toFixed(6)
  if (key.endsWith('_ms')) return value.toFixed(2) + ' ms'
  return value.toLocaleString()
}

function Ghost() {
  return <svg width="38" height="40" viewBox="0 0 38 40" aria-hidden="true">
    <path fill="currentColor" d="M3 37V18a16 16 0 0 1 32 0v19l-8-5-8 6-8-6z"/>
    <path stroke="#10171e" strokeWidth="4" strokeLinecap="round" d="M14 16v4m10-4v4"/>
  </svg>
}

function Timeline({run}: {run?: Run}) {
  const elapsed = run?.elapsed_ms ?? 0
  const horizon = Math.max(6000, Math.ceil(elapsed / 1000) * 1000)
  const pct = (ms: number) => 100 * ms / horizon + '%'
  const stop = run?.stop_ms
  const ghosts = run?.metrics.ghost_spans ?? 0
  return <section className="panel min-w-0">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2>Behind the scenes</h2>
      <span className={ghosts ? 'alert chip' : 'chip'}>{ghosts} ghost spans</span>
    </div>
    <div className="sub">Live trace &amp; ghost detector · {run?.status ?? 'idle'}</div>
    <div className="waterfall">
      <div className="axis">
        {[0, 1, 2, 3, 4].map(i => <span key={i}>{i * horizon / 4000}s</span>)}
        {stop != null && <div className="marker" style={{ left: pct(stop) }}>
          <strong className={stop > horizon / 2 ? 'right-0' : 'left-0'}>User Clicked Stop</strong>
        </div>}
      </div>
      {steps.map((name, i) => {
        const row = run?.spans[i]
        const model = [0, 3, 8].includes(i)
        const duration = row ? (row.end_ms ?? elapsed) - row.start_ms : 0
        return <div className="track" key={name}>
          <span className={row ? '' : 'dim'}>{name}</span>
          <div className="gridlines">
            {row && <div className={'bar ' + (row.after_cancel ? 'ghost' : model ? 'model' : 'tool')
              + ' ' + row.status}
              title={name + ' · ' + row.status + ' · ' + duration.toFixed(1) + ' ms'
                + (row.input_tokens != null ? ' · ' + row.input_tokens + ' in / ' + row.output_tokens + ' out' : '')}
              style={{left: pct(row.start_ms), width: pct(duration)}}/>}
          </div>
        </div>
      })}
    </div>
    <div className="flex flex-wrap gap-4 legend">
      <span>Model</span><span>Tool</span><span>Ghost</span><span>▧ Cancelled</span>
      <span className="ml-auto">{(elapsed / 1000).toFixed(2)} s</span>
    </div>
    <div className="totals">
      <span>{format('', run?.metrics.total_tokens)} tokens</span>
      <span>{format('cost', run?.metrics.total_cost)} est.</span>
      <span className="alert">{format('', run?.metrics.wasted_tokens)} ghost tokens · {format('cost', run?.metrics.wasted_cost)} est.</span>
    </div>
    {run?.trace_id && <small className="break-all">Sentry trace · {run.trace_id}</small>}
  </section>
}

async function post(path: string, mode?: Mode): Promise<Run> {
  const response = await fetch('/api/runs' + path, {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: mode ? JSON.stringify({mode}) : undefined,
  })
  if (!response.ok) throw new Error('Request failed')
  return response.json()
}

function App() {
  const [config, setConfig] = useState<{source: string; model: string; tracing: boolean}>()
  const [mode, select] = useState<Mode>('leaky')
  const [history, save] = useState<Partial<Record<Mode, Run>>>({})
  const [pending, setPending] = useState(false)
  const [stopping, setStopping] = useState(false)
  const [error, setError] = useState('')
  const run = history[mode]
  const running = run?.status === 'running'
  const stopped = stopping || run?.stop_ms != null
  const busy = pending || running
  const id = run?.id

  useEffect(() => {
    fetch('/api/config').then(response => response.json()).then(setConfig)
      .catch(() => setError('Cannot reach the API. Check the backend and reload.'))
  }, [])

  useEffect(() => {
    if (!id || !running) return
    const stream = new EventSource('/api/runs/' + id + '/events')
    stream.onmessage = event => {
      const data: Run = JSON.parse(event.data)
      save(old => ({...old, [mode]: data}))
      setError(message => message.startsWith('Trace disconnected') ? '' : message)
      if (data.status !== 'running') {
        stream.close()
        setStopping(false)
      }
    }
    stream.onerror = () => {
      setStopping(true)
      setError('Trace disconnected. Reconnecting to check backend status…')
      // A connection can fail before the server observes an SSE disconnect.
      void post('/' + id + '/stop').catch(() => {
        setError('Trace disconnected. Stop unconfirmed. Check the API connection.')
      })
    }
    return () => stream.close()
  }, [id, running, mode])

  async function start() {
    setPending(true)
    setError('')
    setStopping(false)
    try {
      const next = await post('', mode)
      save(old => ({...old, [mode]: next}))
    } catch {
      setError('Could not start the investigation. Check the API server.')
    } finally {
      setPending(false)
    }
  }

  async function stop() {
    setError('')
    setStopping(true)
    try {
      await post('/' + id + '/stop')
    } catch {
      setStopping(false)
      setError('Stop request failed. Retry Stop.')
    }
  }

  return <main className="max-w-7xl mx-auto px-4 sm:px-8 pb-12">
    <header className="flex flex-wrap gap-4 items-center justify-between">
      <div className="flex items-center gap-3 brand"><Ghost/>Ghostwork</div>
      <div className="switch" aria-label="Mode">
        {modes.map(m => <button key={m} disabled={busy} aria-pressed={mode === m}
          onClick={() => {select(m); setError('')}}>{m === 'leaky' ? 'Leaky (Before)' : 'Fixed (After)'}</button>)}
      </div>
    </header>
    <div className="intro">
      <div className="eyebrow">Release readiness / cancellation lab</div>
      <h1>I clicked Stop. <span>My AI agent kept spending money.</span></h1>
      <p>Stop during a tool call. Watch the worker, then repeat in the other mode.</p>
    </div>
    <div className="grid gap-5 lg:grid-cols-[.78fr_1.4fr]">
      <section className="panel flex flex-col">
        <h2>User-facing UI</h2>
        <div className="sub">ReleaseReadinessAgent</div>
        <div className="project">
          <h3>Project Northstar <span>v2.4.0</span></h3>
          <div>18 open issues · 12 CI jobs · 24 changes</div>
        </div>
        <div className="flex-1 py-6" aria-live="polite">
          <div className={'status ' + (stopped ? 'alert' : '')}>
            {stopped ? 'Stopped' : pending ? 'Starting…' : running ? 'Investigating…'
              : run?.result?.decision ?? (run?.error ? 'Failed' : 'Ready')}
          </div>
          <p>{stopped ? 'Investigation stopped by user.' : run?.result?.report ??
            (running ? run.spans.at(-1)?.name : 'Review release risks and decide whether to ship.')}</p>
        </div>
        <button className="start" disabled={busy} onClick={start}>Start Release Readiness Investigation</button>
        <button className="stop" disabled={!running || stopped} onClick={stop}>■ &nbsp; STOP AGENT</button>
        {config && <small className="break-all">{config.source} · {config.model}
          {config.tracing ? ' · Sentry enabled' : ' · Local trace'}</small>}
        {(error || run?.error) && <p role="alert" className="alert">{error || run?.error}</p>}
      </section>
      <Timeline run={run}/>
    </div>
    <div className="flex flex-wrap items-baseline justify-between mt-8 mb-3 gap-2">
      <h2>Before vs After</h2><p>Latest run per mode · counted by start time</p>
    </div>
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
      {metrics.map(([title, key]) => <section className="card" key={key}>
        <h4>{title}</h4>
        {modes.map(m => <div key={m} className="flex justify-between gap-2">
          {m === 'leaky' ? 'Before' : 'After'}
          <b className={m === 'leaky' ? 'alert' : 'mint'}>{format(key, history[m]?.metrics[key])}</b>
        </div>)}
      </section>)}
    </div>
    {Object.values(history).some(r => r.source === 'SIMULATED_NON_SUBMISSION') &&
      <small>SIMULATED_NON_SUBMISSION · Synthetic tokens and illustrative prices only.</small>}
  </main>
}

createRoot(document.getElementById('root')!).render(<App/>)
