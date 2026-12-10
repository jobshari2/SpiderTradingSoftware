import { Condition, Operand, RuleSet } from '../api';
import { useIndicators } from '../hooks';
import { TFS } from './ui';

const OPS: [string, string][] = [
  ['gt', '>'],
  ['gte', '≥'],
  ['lt', '<'],
  ['lte', '≤'],
  ['eq', '='],
  ['crosses_above', 'crosses above'],
  ['crosses_below', 'crosses below'],
  ['rising', 'rising for N bars'],
  ['falling', 'falling for N bars'],
];

export const blankCond = (): Condition => ({ left: { ind: 'RSI', params: [14] }, op: 'gt', right: { value: 60 }, within: 1 });

function OperandEdit({ v, onChange, allowValue, defaultTf }: { v: Operand; onChange: (o: Operand) => void; allowValue?: boolean; defaultTf?: string }) {
  const cat = useIndicators();
  const inds = cat?.indicators || [];
  const isValue = v.ind === undefined || v.ind === '';
  const spec = inds.find((i) => i.name === v.ind);
  return (
    <span className="opnd">
      <select
        value={isValue ? '__value' : v.ind}
        onChange={(e) => {
          const name = e.target.value;
          if (name === '__value') return onChange({ value: 0 });
          const sp = inds.find((i) => i.name === name);
          onChange({ ind: name, params: sp ? sp.params.map((p: any) => p.default) : [], output: sp?.outputs?.length > 1 ? sp.outputs[0] : name === 'PRICE' ? 'close' : undefined, tf: v.tf });
        }}
      >
        {allowValue && <option value="__value">Number</option>}
        {inds.map((i) => (
          <option key={i.name} value={i.name}>
            {i.label}
          </option>
        ))}
      </select>
      {isValue ? (
        <input type="number" value={v.value ?? 0} step="any" onChange={(e) => onChange({ value: Number(e.target.value) })} />
      ) : (
        <>
          {spec?.params?.map((p: any, k: number) => (
            <input
              key={p.name}
              type="number"
              title={p.label}
              step="any"
              value={(v.params?.[k] as any) ?? p.default}
              onChange={(e) => {
                const params = [...(v.params || spec.params.map((x: any) => x.default))];
                params[k] = Number(e.target.value);
                onChange({ ...v, params });
              }}
            />
          ))}
          {spec && spec.outputs.length > 1 && (
            <select value={v.output || spec.outputs[0]} onChange={(e) => onChange({ ...v, output: e.target.value })}>
              {spec.outputs.map((o: string) => (
                <option key={o}>{o}</option>
              ))}
            </select>
          )}
          <select value={v.tf || ''} title="Timeframe (blank = scan timeframe)" onChange={(e) => onChange({ ...v, tf: e.target.value || undefined })}>
            <option value="">{defaultTf ? `tf (${defaultTf})` : 'tf'}</option>
            {TFS.map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
          <select value={v.shift || 0} title="Bars back" onChange={(e) => onChange({ ...v, shift: Number(e.target.value) || undefined })}>
            {[0, 1, 2, 3, 5, 10].map((n) => (
              <option key={n} value={n}>
                {n ? `${n} bar${n > 1 ? 's' : ''} ago` : 'now'}
              </option>
            ))}
          </select>
        </>
      )}
    </span>
  );
}

export default function ConditionBuilder({ value, onChange, defaultTf }: { value: RuleSet; onChange: (r: RuleSet) => void; defaultTf?: string }) {
  const set = (i: number, c: Condition) => onChange({ ...value, conditions: value.conditions.map((x, j) => (j === i ? c : x)) });
  return (
    <div>
      <div className="row" style={{ marginBottom: 6 }}>
        <span className="muted small">Match</span>
        <select value={value.logic} onChange={(e) => onChange({ ...value, logic: e.target.value as any })}>
          <option value="AND">ALL conditions (AND)</option>
          <option value="OR">ANY condition (OR)</option>
        </select>
      </div>
      {value.conditions.map((c, i) => (
        <div className="cond" key={i}>
          <OperandEdit v={c.left} onChange={(o) => set(i, { ...c, left: o })} defaultTf={defaultTf} />
          <select value={c.op} onChange={(e) => set(i, { ...c, op: e.target.value })}>
            {OPS.map(([k, l]) => (
              <option key={k} value={k}>
                {l}
              </option>
            ))}
          </select>
          {c.op === 'rising' || c.op === 'falling' ? (
            <input type="number" title="bars" value={c.right?.value ?? 3} onChange={(e) => set(i, { ...c, right: { value: Number(e.target.value) } })} />
          ) : (
            <OperandEdit v={c.right || { value: 0 }} onChange={(o) => set(i, { ...c, right: o })} allowValue defaultTf={defaultTf} />
          )}
          {(c.op === 'crosses_above' || c.op === 'crosses_below') && (
            <label className="row small muted">
              within
              <input type="number" style={{ width: 50 }} value={c.within || 1} min={1} onChange={(e) => set(i, { ...c, within: Number(e.target.value) })} />
              bars
            </label>
          )}
          <span className="spacer" />
          <button className="sm ghost" onClick={() => onChange({ ...value, conditions: value.conditions.filter((_, j) => j !== i) })}>
            ✕
          </button>
        </div>
      ))}
      <button className="sm" onClick={() => onChange({ ...value, conditions: [...value.conditions, blankCond()] })}>
        + Add condition
      </button>
    </div>
  );
}

export function describeRules(r: RuleSet | null | undefined): string {
  if (!r?.conditions?.length) return '';
  const o = (x?: Operand) => (!x ? '0' : x.ind ? `${x.ind}${x.params?.length ? '(' + x.params.join(',') + ')' : ''}${x.output && x.output !== 'close' ? '.' + x.output : ''}${x.tf ? '[' + x.tf + ']' : ''}${x.shift ? `[-${x.shift}]` : ''}` : String(x.value));
  const sym: any = { gt: '>', gte: '≥', lt: '<', lte: '≤', eq: '=', crosses_above: '↑ crosses', crosses_below: '↓ crosses', rising: 'rising', falling: 'falling' };
  return r.conditions.map((c) => `${o(c.left)} ${sym[c.op] || c.op} ${o(c.right)}`).join(` ${r.logic} `);
}
