import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api';
import { Card, Err, Kpi, Page } from '../components/ui';
import { useLoad } from '../hooks';

export default function Settings() {
  const [sp] = useSearchParams();
  const { data: s, error, reload } = useLoad(() => api.get('/status'), [], 3000);
  const [token, setToken] = useState('');
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const u = s?.upstox;
  const live = s?.live;
  const feed = live?.feed;
  return (
    <Page title="Settings & Status" sub="Data connection, live feed and background jobs">
      {sp.get('login') === 'ok' && <div className="note">Upstox login completed — token stored for today.</div>}
      {sp.get('login') === 'failed' && <div className="err">Upstox login failed ({sp.get('reason')}).</div>}
      <Err msg={error} />
      {s && (
        <>
          <div className="grid g4" style={{ marginBottom: 12 }}>
            <Kpi label="Upstox" value={<span className={u.connected ? 'up' : u.has_token ? 'warn' : 'down'}>{u.connected ? 'Connected' : u.has_token ? 'Token set' : 'No token'}</span>} sub={`source: ${u.token_source}${u.last_error ? ' · ' + u.last_error : ''}`} />
            <Kpi label="Live feed (websocket)" value={<span className={feed?.connected ? 'up' : 'muted'}>{feed?.connected ? 'Streaming' : feed?.enabled ? 'Connecting…' : 'Idle'}</span>} sub={`${feed?.subscribed || 0} instruments · ${feed?.messages || 0} messages${feed?.last_error ? ' · ' + feed.last_error : ''}`} />
            <Kpi label="Quotes engine" value={live?.symbols || 0} sub={`polls ${live?.polls} · last ${live?.last_poll || '–'} · levels ${live?.levels_loaded}/${live?.levels_total}`} />
            <Kpi label="API budget" value={`${u.limiter.last_minute}/min`} sub={`${u.limiter.last_30min} in 30 min (cap 2000) · ${u.limiter.background} background`} />
          </div>
          <div className="grid g2">
            <Card title="Upstox access token">
              <p className="small muted" style={{ marginTop: 0 }}>
                The backend reads <code className="f">UPSTOX_ACCESS_TOKEN</code> from <code className="f">.env</code> at start-up. Upstox tokens expire daily at ~03:30 IST — paste a fresh one here, or use the OAuth login if
                <code className="f">UPSTOX_API_KEY</code>/<code className="f">UPSTOX_API_SECRET</code> are configured.
              </p>
              <div className="row">
                <input type="password" placeholder="Paste access token" value={token} onChange={(e) => setToken(e.target.value)} style={{ flex: 1 }} autoComplete="off" />
                <button
                  className="primary"
                  disabled={token.length < 20}
                  onClick={async () => {
                    try {
                      const r = await api.post('/upstox/token', { token });
                      setMsg(`Token accepted${r.profile?.user_name ? ' for ' + r.profile.user_name : ''}.`);
                      setErr('');
                      setToken('');
                      reload();
                    } catch (e: any) {
                      setErr(e.message);
                    }
                  }}
                >
                  Use token
                </button>
                {u.oauth_available && (
                  <a href="/api/upstox/login">
                    <button>Login with Upstox</button>
                  </a>
                )}
              </div>
              {msg && <div className="note">{msg}</div>}
              <Err msg={err} />
            </Card>
            <Card title="System">
              <table className="t">
                <tbody>
                  <tr>
                    <td>Server time (IST)</td>
                    <td className="mono">{s.server_time}</td>
                  </tr>
                  <tr>
                    <td>Market</td>
                    <td>{s.market_open ? <span className="badge green">open</span> : <span className="badge">closed</span>}</td>
                  </tr>
                  <tr>
                    <td>Instruments</td>
                    <td>
                      {s.instruments.equities} equities · {s.instruments.fno} F&O stocks · {s.instruments.indices} indices
                    </td>
                  </tr>
                  <tr>
                    <td>Delta Dash</td>
                    <td>
                      {s.deltadash.running ? `refreshing ${s.deltadash.progress[0]}/${s.deltadash.progress[1]}` : 'idle'} · updated {s.deltadash.updated || '–'}
                    </td>
                  </tr>
                  <tr>
                    <td>Order routing</td>
                    <td>
                      <span className="badge amber">Paper only</span> <span className="small muted">algos simulate fills; no broker orders are sent</span>
                    </td>
                  </tr>
                  <tr>
                    <td>Boot</td>
                    <td className="small">{typeof s.boot === 'object' ? Object.entries(s.boot).map(([k, v]) => `${k}: ${v}`).join(' · ') : String(s.boot)}</td>
                  </tr>
                </tbody>
              </table>
            </Card>
          </div>
          <Card title="About">
            <div className="small">
              Built from the feature study of Spider Software's products. Read the{' '}
              <a href="/features-doc/features.html" target="_blank" rel="noreferrer">
                feature documentation
              </a>{' '}
              for what each module does and how it is meant to be used.
            </div>
          </Card>
        </>
      )}
    </Page>
  );
}
